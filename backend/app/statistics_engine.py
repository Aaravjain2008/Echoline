"""Stage 5 deterministic baseline, robust-deviation flagging, and 1-week report engine.

Statistics code performs ALL calculations and flagging.
Flagged features ONLY:
  - speaking_pace_wpm (speaking pace)
  - pause_frequency_per_min (pause frequency)
  - mean_pause_length_s (pause length)
  - pitch_variation_st (pitch variation)
Loudness and background noise are quality context only and are NEVER flagged.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from app.audio_pipeline import GapEvent
from app.database import StoredUtterance

FLAGGED_FEATURES: tuple[str, ...] = (
    "speaking_pace_wpm",
    "pause_frequency_per_min",
    "mean_pause_length_s",
    "pitch_variation_st",
)

FEATURE_LABELS: dict[str, str] = {
    "speaking_pace_wpm": "Speaking pace (wpm)",
    "pause_frequency_per_min": "Pause frequency (/min)",
    "mean_pause_length_s": "Mean pause length (s)",
    "pitch_variation_st": "Pitch variation (semitones)",
}

NO_CHANGE_DISCLAIMER = (
    "No change detected never means the user is well. "
    "This is a research prototype and does not diagnose or replace care."
)


class BaselineConfig(BaseModel):
    learning_target_days: int = Field(default=14, ge=1)
    min_qualifying_days: int = Field(default=10, ge=1)
    min_usable_seconds_per_day: float = Field(default=300.0, ge=1.0)
    deviation_threshold: float = Field(default=2.0, gt=0.0)
    min_flagged_days: int = Field(default=3, ge=1)
    window_days: int = Field(default=7, ge=1)
    mad_floor_ratio: float = Field(default=0.05, gt=0.0)


class FeatureBaseline(BaseModel):
    feature: str
    median: float
    robust_spread: float
    sample_days: int


class BaselineSummary(BaseModel):
    language_mix: str
    qualifying_days: int
    features: dict[str, FeatureBaseline]


class DailyFeatureSummary(BaseModel):
    day_date: str
    language_mix: str
    usable_seconds: float
    utterance_count: int
    medians: dict[str, float]
    mean_snr_db: float
    mean_loudness_dbfs: float


class FlagFinding(BaseModel):
    finding_id: str
    feature: str
    feature_label: str
    direction: Literal["higher", "lower"]
    measured_description: str
    flagged_days: list[str]
    flagged_day_count: int
    week_median: float
    baseline_median: float
    robust_spread: float
    max_robust_deviation: float
    marked_wrong: bool = False
    feedback_reason: str = ""


class StructuredFinding(BaseModel):
    finding_id: str
    category: Literal["flag", "coverage", "comparison", "learning", "no_change", "quality_context"]
    summary: str
    numbers: dict[str, float | int | str] = Field(default_factory=dict)


class WeeklyReport(BaseModel):
    report_id: str
    week_start: str
    week_end: str
    language_mix: str
    phase: Literal["learning", "monitoring"]
    still_learning: bool
    learning_reason: Optional[str] = None
    is_demo: bool = False
    usable_days_in_window: int
    total_usable_minutes_in_window: float
    gap_count_in_window: int
    uncertainty_note: str
    disclaimer: str = NO_CHANGE_DISCLAIMER
    flags: list[FlagFinding] = Field(default_factory=list)
    findings: list[StructuredFinding] = Field(default_factory=list)
    daily_summaries: list[DailyFeatureSummary] = Field(default_factory=list)
    comparison_summary: str = ""
    user_notes: list[dict[str, object]] = Field(default_factory=list)
    template_narrative: str = ""


def _robust_spread(values: np.ndarray, median: float, mad_floor_ratio: float) -> float:
    mad = float(np.median(np.abs(values - median)))
    scaled = 1.4826 * mad
    floor = max(abs(median) * mad_floor_ratio, 1e-3)
    return max(scaled, floor)


def _measured_phrase(feature: str, direction: Literal["higher", "lower"]) -> str:
    phrases = {
        ("speaking_pace_wpm", "lower"): "slower than your usual",
        ("speaking_pace_wpm", "higher"): "faster than your usual",
        ("pause_frequency_per_min", "higher"): "more frequent pauses than your usual",
        ("pause_frequency_per_min", "lower"): "fewer pauses than your usual",
        ("mean_pause_length_s", "higher"): "longer pauses than your usual",
        ("mean_pause_length_s", "lower"): "shorter pauses than your usual",
        ("pitch_variation_st", "lower"): "less pitch variation than your usual",
        ("pitch_variation_st", "higher"): "more pitch variation than your usual",
    }
    return phrases.get((feature, direction), f"{direction} than your usual")


def compute_daily_summaries(
    utterances: list[StoredUtterance],
    language_mix: str,
) -> list[DailyFeatureSummary]:
    """Aggregate utterances into per-day medians for a single language mix."""
    filtered = [u for u in utterances if u.language_mix == language_mix]
    if not filtered:
        return []

    rows = []
    for u in filtered:
        rows.append(
            {
                "day_date": u.timestamp.astimezone(timezone.utc).date().isoformat(),
                "duration_seconds": u.duration_seconds,
                "speaking_pace_wpm": u.features.speaking_pace_wpm,
                "pause_frequency_per_min": u.features.pause_frequency_per_min,
                "mean_pause_length_s": u.features.mean_pause_length_s,
                "pitch_variation_st": u.features.pitch_variation_st,
                "snr_db": u.features.snr_db,
                "loudness_dbfs": u.features.loudness_dbfs,
            }
        )
    df = pd.DataFrame(rows)
    summaries: list[DailyFeatureSummary] = []
    for day_date, group in df.groupby("day_date", sort=True):
        medians = {feat: round(float(group[feat].median()), 4) for feat in FLAGGED_FEATURES}
        summaries.append(
            DailyFeatureSummary(
                day_date=str(day_date),
                language_mix=language_mix,
                usable_seconds=round(float(group["duration_seconds"].sum()), 2),
                utterance_count=int(len(group)),
                medians=medians,
                mean_snr_db=round(float(group["snr_db"].mean()), 2),
                mean_loudness_dbfs=round(float(group["loudness_dbfs"].mean()), 2),
            )
        )
    return summaries


def evaluate_learning_and_baseline(
    daily: list[DailyFeatureSummary],
    language_mix: str,
    config: BaselineConfig,
    existing_baseline: Optional[BaselineSummary] = None,
) -> tuple[Literal["learning", "monitoring"], Optional[BaselineSummary], Optional[str], int]:
    """Determine Phase 1/2 state and build provisional baseline if criteria are met."""
    if existing_baseline is not None:
        return "monitoring", existing_baseline, None, max(config.learning_target_days, len(daily))

    total_days_observed = len(daily)
    qualifying = [d for d in daily if d.usable_seconds >= config.min_usable_seconds_per_day]

    if total_days_observed < config.learning_target_days:
        reason = (
            f"Still learning (day {max(1, total_days_observed)} of {config.learning_target_days}): "
            f"{len(qualifying)} of {config.min_qualifying_days} qualifying days (>= {config.min_usable_seconds_per_day / 60.0:.1f} min) collected."
        )
        return "learning", None, reason, max(1, total_days_observed)

    if len(qualifying) < config.min_qualifying_days:
        reason = (
            f"Still learning past day {config.learning_target_days}: only {len(qualifying)} of "
            f"{config.min_qualifying_days} required days have at least {config.min_usable_seconds_per_day / 60.0:.1f} minutes of usable speech."
        )
        return "learning", None, reason, total_days_observed

    # Build provisional baseline from qualifying days
    features: dict[str, FeatureBaseline] = {}
    for feat in FLAGGED_FEATURES:
        vals = np.array([d.medians[feat] for d in qualifying], dtype=np.float64)
        med = float(np.median(vals))
        spread = _robust_spread(vals, med, config.mad_floor_ratio)
        features[feat] = FeatureBaseline(
            feature=feat,
            median=round(med, 4),
            robust_spread=round(spread, 4),
            sample_days=len(qualifying),
        )

    baseline = BaselineSummary(
        language_mix=language_mix,
        qualifying_days=len(qualifying),
        features=features,
    )
    return "monitoring", baseline, None, total_days_observed


def generate_weekly_report(
    utterances: list[StoredUtterance],
    gaps: list[GapEvent],
    user_notes: list[dict[str, object]],
    flag_feedback: dict[str, dict[str, object]],
    language_mix: str = "en",
    config: Optional[BaselineConfig] = None,
    existing_baseline: Optional[BaselineSummary] = None,
    previous_report: Optional[WeeklyReport] = None,
    week_end_date: Optional[str] = None,
    is_demo: bool = False,
) -> tuple[WeeklyReport, Optional[BaselineSummary]]:
    """Compute a 1-week report with ID-tagged structured findings."""
    cfg = config or BaselineConfig()
    daily = compute_daily_summaries(utterances, language_mix=language_mix)

    if week_end_date is None:
        if daily:
            end_dt = datetime.fromisoformat(daily[-1].day_date).date()
        else:
            end_dt = datetime.now(timezone.utc).date()
    else:
        end_dt = datetime.fromisoformat(week_end_date).date()

    start_dt = end_dt - timedelta(days=cfg.window_days - 1)
    week_start_str = start_dt.isoformat()
    week_end_str = end_dt.isoformat()
    report_id = f"R-{week_end_str}-{language_mix}"

    daily_up_to_end = [d for d in daily if d.day_date <= week_end_str]
    phase, baseline, learning_reason, _ = evaluate_learning_and_baseline(
        daily_up_to_end, language_mix=language_mix, config=cfg, existing_baseline=existing_baseline
    )

    window_daily = [d for d in daily if week_start_str <= d.day_date <= week_end_str]
    usable_days = len(window_daily)
    total_usable_min = round(sum(d.usable_seconds for d in window_daily) / 60.0, 2)

    window_gaps = [
        g for g in gaps
        if week_start_str <= g.started_at.astimezone(timezone.utc).date().isoformat() <= week_end_str
    ]
    window_notes = [n for n in user_notes if week_start_str <= str(n.get("day_date", "")) <= week_end_str]

    findings: list[StructuredFinding] = []
    flags: list[FlagFinding] = []
    finding_idx = 1

    def next_fid() -> str:
        nonlocal finding_idx
        fid = f"F-{week_end_str}-{finding_idx:02d}"
        finding_idx += 1
        return fid

    # Coverage finding
    cov_fid = next_fid()
    findings.append(
        StructuredFinding(
            finding_id=cov_fid,
            category="coverage",
            summary=(
                f"Collected {total_usable_min:.1f} minutes of usable {language_mix} speech across "
                f"{usable_days} of {cfg.window_days} days, with {len(window_gaps)} logged recording gaps."
            ),
            numbers={
                "usable_minutes": total_usable_min,
                "usable_days": usable_days,
                "window_days": cfg.window_days,
                "gap_count": len(window_gaps),
            },
        )
    )

    # Quality context finding (never flagged)
    if window_daily:
        avg_snr = round(float(np.mean([d.mean_snr_db for d in window_daily])), 2)
        avg_loud = round(float(np.mean([d.mean_loudness_dbfs for d in window_daily])), 2)
        findings.append(
            StructuredFinding(
                finding_id=next_fid(),
                category="quality_context",
                summary=f"Average audio context: loudness {avg_loud:.1f} dBFS, estimated SNR {avg_snr:.1f} dB (not flagged).",
                numbers={"mean_loudness_dbfs": avg_loud, "mean_snr_db": avg_snr},
            )
        )

    # Uncertainty note
    if usable_days < 3 or total_usable_min < 15.0:
        uncertainty_note = (
            f"High uncertainty: only {usable_days} days and {total_usable_min:.1f} minutes of usable speech in this 7-day window."
        )
    else:
        uncertainty_note = f"Moderate-to-good data coverage ({usable_days} days, {total_usable_min:.1f} minutes)."

    if phase == "learning" or baseline is None:
        findings.append(
            StructuredFinding(
                finding_id=next_fid(),
                category="learning",
                summary=learning_reason or "Still in Phase 1 learning; no change alerts are issued.",
                numbers={"usable_days": usable_days},
            )
        )
        template = (
            f"1-Week Summary ({week_start_str} to {week_end_str}) — Still Learning [{cov_fid}]. "
            f"{learning_reason or ''} {uncertainty_note} {NO_CHANGE_DISCLAIMER}"
        ).strip()
        report = WeeklyReport(
            report_id=report_id,
            week_start=week_start_str,
            week_end=week_end_str,
            language_mix=language_mix,
            phase="learning",
            still_learning=True,
            learning_reason=learning_reason,
            is_demo=is_demo,
            usable_days_in_window=usable_days,
            total_usable_minutes_in_window=total_usable_min,
            gap_count_in_window=len(window_gaps),
            uncertainty_note=uncertainty_note,
            flags=[],
            findings=findings,
            daily_summaries=window_daily,
            comparison_summary="Baseline not yet established.",
            user_notes=window_notes,
            template_narrative=template,
        )
        return report, None

    # Phase 2: check each of the 4 flagged features
    for feat in FLAGGED_FEATURES:
        base = baseline.features[feat]
        flagged_days_higher: list[str] = []
        flagged_days_lower: list[str] = []
        max_dev = 0.0
        week_vals: list[float] = []

        for d in window_daily:
            val = d.medians[feat]
            week_vals.append(val)
            diff = val - base.median
            dev = abs(diff) / base.robust_spread
            if dev > cfg.deviation_threshold:
                max_dev = max(max_dev, dev)
                if diff > 0:
                    flagged_days_higher.append(d.day_date)
                else:
                    flagged_days_lower.append(d.day_date)

        # Require >= min_flagged_days in a consistent direction (or total >= min_flagged_days)
        for direction, day_list in (("higher", flagged_days_higher), ("lower", flagged_days_lower)):
            if len(day_list) >= cfg.min_flagged_days:
                fid = next_fid()
                week_med = round(float(np.median(week_vals)), 3) if week_vals else base.median
                fb = flag_feedback.get(fid, {})
                marked_wrong = bool(fb.get("marked_wrong", False))
                fb_reason = str(fb.get("reason", ""))
                desc = _measured_phrase(feat, direction)
                flag = FlagFinding(
                    finding_id=fid,
                    feature=feat,
                    feature_label=FEATURE_LABELS[feat],
                    direction=direction,
                    measured_description=desc,
                    flagged_days=day_list,
                    flagged_day_count=len(day_list),
                    week_median=week_med,
                    baseline_median=base.median,
                    robust_spread=base.robust_spread,
                    max_robust_deviation=round(max_dev, 2),
                    marked_wrong=marked_wrong,
                    feedback_reason=fb_reason,
                )
                flags.append(flag)
                findings.append(
                    StructuredFinding(
                        finding_id=fid,
                        category="flag",
                        summary=(
                            f"{FEATURE_LABELS[feat]} was {desc} on {len(day_list)} of {cfg.window_days} days "
                            f"(week median {week_med} vs baseline {base.median}, max {max_dev:.2f} robust deviations)."
                        ),
                        numbers={
                            "week_median": week_med,
                            "baseline_median": base.median,
                            "robust_spread": base.robust_spread,
                            "flagged_day_count": len(day_list),
                            "max_robust_deviation": round(max_dev, 2),
                        },
                    )
                )

    if not flags:
        nc_fid = next_fid()
        findings.append(
            StructuredFinding(
                finding_id=nc_fid,
                category="no_change",
                summary=f"No features exceeded {cfg.deviation_threshold:.1f} robust deviations on {cfg.min_flagged_days}+ days. {NO_CHANGE_DISCLAIMER}",
                numbers={"deviation_threshold": cfg.deviation_threshold, "min_flagged_days": cfg.min_flagged_days},
            )
        )

    # Week-over-week comparison
    if previous_report is not None and previous_report.daily_summaries and window_daily:
        prev_pace = float(np.median([d.medians["speaking_pace_wpm"] for d in previous_report.daily_summaries]))
        curr_pace = float(np.median([d.medians["speaking_pace_wpm"] for d in window_daily]))
        comp_summary = (
            f"Compared with prior week ({previous_report.week_start} to {previous_report.week_end}): "
            f"median speaking pace shifted from {prev_pace:.1f} to {curr_pace:.1f} wpm."
        )
    else:
        comp_summary = "No prior completed week available for comparison."

    findings.append(
        StructuredFinding(
            finding_id=next_fid(),
            category="comparison",
            summary=comp_summary,
            numbers={},
        )
    )

    if flags:
        flag_lines = "; ".join(
            f"[{fl.finding_id}] {fl.feature_label}: {fl.measured_description} on {', '.join(fl.flagged_days)} "
            f"(week median {fl.week_median} vs baseline {fl.baseline_median})"
            for fl in flags
        )
        template = (
            f"1-Week Report ({week_start_str} to {week_end_str}): {flag_lines}. "
            f"Coverage [{cov_fid}]: {total_usable_min:.1f} min across {usable_days} days. {uncertainty_note}"
        )
    else:
        template = (
            f"1-Week Report ({week_start_str} to {week_end_str}): No change detected across speaking pace, "
            f"pauses, or pitch variation [{findings[-2].finding_id}]. Coverage [{cov_fid}]: {total_usable_min:.1f} min "
            f"across {usable_days} days. {NO_CHANGE_DISCLAIMER}"
        )

    report = WeeklyReport(
        report_id=report_id,
        week_start=week_start_str,
        week_end=week_end_str,
        language_mix=language_mix,
        phase="monitoring",
        still_learning=False,
        is_demo=is_demo,
        usable_days_in_window=usable_days,
        total_usable_minutes_in_window=total_usable_min,
        gap_count_in_window=len(window_gaps),
        uncertainty_note=uncertainty_note,
        flags=flags,
        findings=findings,
        daily_summaries=window_daily,
        comparison_summary=comp_summary,
        user_notes=window_notes,
        template_narrative=template,
    )
    return report, baseline
