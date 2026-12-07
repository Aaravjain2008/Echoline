"""Stage 5 tests: Phase 1/2 baseline, planted-change detection, no-change false-alarm count, PDF export, and demo mode."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from app.database import StoredUtterance
from app.features import AcousticFeatures
from app.main import ServiceState, create_app
from app.pdf_report import render_weekly_report_pdf
from app.statistics_engine import (
    BaselineConfig,
    NO_CHANGE_DISCLAIMER,
    compute_daily_summaries,
    evaluate_learning_and_baseline,
    generate_weekly_report,
)


def _make_utterance(
    uid: int,
    day: datetime,
    pace: float = 148.0,
    pause_freq: float = 6.0,
    pause_len: float = 0.55,
    pitch_var: float = 2.5,
    duration_s: float = 65.0,
    language_mix: str = "en",
    loudness_dbfs: float = -21.0,
    snr_db: float = 24.0,
) -> StoredUtterance:
    return StoredUtterance(
        id=uid,
        timestamp=day,
        duration_seconds=duration_s,
        language_mix=language_mix,
        detected_language=language_mix,
        transcript_confidence=0.92,
        transcript_text="Synthetic test utterance",
        features=AcousticFeatures(
            duration_seconds=duration_s,
            speaking_pace_wpm=pace,
            syllable_nuclei_per_sec=pace / 42.0,
            pause_count=int(round(pause_freq)),
            pause_frequency_per_min=pause_freq,
            mean_pause_length_s=pause_len,
            median_pause_length_s=pause_len,
            pitch_variation_st=pitch_var,
            pitch_median_hz=175.0,
            pitch_std_hz=22.0,
            voiced_fraction=0.65,
            loudness_dbfs=loudness_dbfs,
            noise_floor_dbfs=loudness_dbfs - snr_db,
            snr_db=snr_db,
            audio_quality="good" if snr_db >= 15 else "noisy",
        ),
    )


def test_phase1_learning_rules_and_language_separation() -> None:
    cfg = BaselineConfig()
    start = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
    utterances: list[StoredUtterance] = []
    uid = 1

    # 14 days, but only 7 days have >= 300s (rest have 120s) -> must stay learning
    for d in range(14):
        day_dt = start + timedelta(days=d)
        segs = 6 if d < 7 else 2
        for s in range(segs):
            utterances.append(_make_utterance(uid, day_dt + timedelta(minutes=s * 5), duration_s=60.0))
            uid += 1

    daily = compute_daily_summaries(utterances, "en")
    phase, base, reason, _ = evaluate_learning_and_baseline(daily, "en", cfg)
    assert phase == "learning"
    assert base is None
    assert reason is not None and "7 of 10" in reason

    # Day 7 report must be marked still_learning with zero alerts
    w1, _ = generate_weekly_report(
        utterances=utterances,
        gaps=[],
        user_notes=[],
        flag_feedback={},
        language_mix="en",
        config=cfg,
        week_end_date=(start + timedelta(days=6)).date().isoformat(),
    )
    assert w1.still_learning is True
    assert w1.flags == []

    # Add 3 more qualifying days (>= 300s) -> now 10 qualifying days -> provisional baseline built
    for d in range(7, 10):
        day_dt = start + timedelta(days=d)
        for s in range(4):
            utterances.append(_make_utterance(uid, day_dt + timedelta(minutes=s * 5), duration_s=60.0))
            uid += 1

    daily2 = compute_daily_summaries(utterances, "en")
    phase2, base2, _, _ = evaluate_learning_and_baseline(daily2, "en", cfg)
    assert phase2 == "monitoring"
    assert base2 is not None
    assert base2.qualifying_days == 10

    # Hindi utterances stay isolated and do not pollute English baseline
    utterances.append(_make_utterance(uid, start, pace=210.0, language_mix="hi"))
    assert len(compute_daily_summaries(utterances, "hi")) == 1
    assert compute_daily_summaries(utterances, "en")[0].medians["speaking_pace_wpm"] == 148.0


def test_planted_changes_detected_and_loudness_never_flagged() -> None:
    rng = np.random.default_rng(101)
    cfg = BaselineConfig()
    start = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
    utterances: list[StoredUtterance] = []
    uid = 1

    # 14 baseline days
    for d in range(14):
        day_dt = start + timedelta(days=d)
        for s in range(6):
            utterances.append(
                _make_utterance(
                    uid,
                    day_dt + timedelta(minutes=s * 5),
                    pace=float(rng.normal(150.0, 3.0)),
                    pause_freq=float(rng.normal(6.0, 0.4)),
                    pause_len=float(rng.normal(0.55, 0.03)),
                    pitch_var=float(rng.normal(2.5, 0.12)),
                )
            )
            uid += 1

    # Week 3: plant slower pace & longer pauses on 4 of 7 days + extreme loudness/noise shift on all 7 days
    for d in range(14, 21):
        day_dt = start + timedelta(days=d)
        planted = d >= 17  # 4 days
        for s in range(6):
            utterances.append(
                _make_utterance(
                    uid,
                    day_dt + timedelta(minutes=s * 5),
                    pace=float(rng.normal(115.0 if planted else 150.0, 3.0)),
                    pause_freq=float(rng.normal(6.0, 0.4)),
                    pause_len=float(rng.normal(1.10 if planted else 0.55, 0.03)),
                    pitch_var=float(rng.normal(2.5, 0.12)),
                    loudness_dbfs=-38.0,  # large mic-distance change; must NEVER be flagged
                    snr_db=6.0,
                )
            )
            uid += 1

    daily = compute_daily_summaries(utterances, "en")
    _, baseline, _, _ = evaluate_learning_and_baseline(daily, "en", cfg)
    assert baseline is not None

    report, _ = generate_weekly_report(
        utterances=utterances,
        gaps=[],
        user_notes=[],
        flag_feedback={},
        language_mix="en",
        config=cfg,
        existing_baseline=baseline,
        week_end_date=(start + timedelta(days=20)).date().isoformat(),
    )
    flagged_features = {f.feature for f in report.flags}
    assert "speaking_pace_wpm" in flagged_features
    assert "mean_pause_length_s" in flagged_features
    assert "loudness_dbfs" not in flagged_features
    assert "snr_db" not in flagged_features
    pace_flag = next(f for f in report.flags if f.feature == "speaking_pace_wpm")
    assert pace_flag.measured_description == "slower than your usual"
    assert pace_flag.flagged_day_count == 4


def test_no_change_synthetic_weeks_false_alarm_count() -> None:
    rng = np.random.default_rng(202)
    cfg = BaselineConfig()
    start = datetime(2026, 10, 1, 10, 0, tzinfo=timezone.utc)
    utterances: list[StoredUtterance] = []
    uid = 1

    # 14 baseline days + 70 monitoring days (10 weeks) with no planted change
    for d in range(84):
        day_dt = start + timedelta(days=d)
        for s in range(6):
            utterances.append(
                _make_utterance(
                    uid,
                    day_dt + timedelta(minutes=s * 5),
                    pace=float(rng.normal(150.0, 4.0)),
                    pause_freq=float(rng.normal(6.0, 0.5)),
                    pause_len=float(rng.normal(0.55, 0.04)),
                    pitch_var=float(rng.normal(2.5, 0.15)),
                )
            )
            uid += 1

    daily = compute_daily_summaries(utterances, "en")
    _, baseline, _, _ = evaluate_learning_and_baseline(daily[:14], "en", cfg)
    assert baseline is not None

    false_alarms = 0
    for week in range(10):
        end_d = start + timedelta(days=14 + week * 7 + 6)
        rep, _ = generate_weekly_report(
            utterances=utterances,
            gaps=[],
            user_notes=[],
            flag_feedback={},
            language_mix="en",
            config=cfg,
            existing_baseline=baseline,
            week_end_date=end_d.date().isoformat(),
        )
        false_alarms += len(rep.flags)
        if not rep.flags:
            assert NO_CHANGE_DISCLAIMER in rep.template_narrative

    print(f"\n[Stage 5 Synthetic No-Change Benchmark] 10 weeks evaluated | false_alarms={false_alarms}")
    assert false_alarms == 0


def test_demo_mode_pdf_export_and_flag_feedback(tmp_path: Path) -> None:
    state = ServiceState(
        token="stage5-token",
        db_key=secrets.token_hex(32),
        state_dir=tmp_path / "stage5_state",
        enable_audio_capture=False,
        enable_scheduler=False,
    )
    headers = {"Authorization": "Bearer stage5-token"}
    with TestClient(create_app(state)) as client:
        demo_resp = client.post("/v1/demo/simulate", headers=headers)
        assert demo_resp.status_code == 200
        reports = demo_resp.json()
        assert len(reports) == 3
        assert all(r["is_demo"] is True for r in reports)
        assert reports[0]["still_learning"] is True
        assert len(reports[2]["flags"]) >= 1

        # Mark first flag as wrong
        fid = reports[2]["flags"][0]["finding_id"]
        fb_resp = client.post(
            f"/v1/flags/{fid}/feedback",
            headers=headers,
            json={"marked_wrong": True, "reason": "Had a cold"},
        )
        assert fb_resp.status_code == 200

        # Export PDF
        rep_id = reports[2]["report_id"]
        pdf_resp = client.get(f"/v1/reports/weekly/{rep_id}/pdf", headers=headers)
        assert pdf_resp.status_code == 200
        assert pdf_resp.content.startswith(b"%PDF-")

        # Direct PDF helper check
        raw_pdf = render_weekly_report_pdf(state.generate_and_save_report("en"))
        assert raw_pdf.startswith(b"%PDF-")
