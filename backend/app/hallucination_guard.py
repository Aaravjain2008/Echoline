"""Hallucination, citation, clinical-language, number, and date validator for Stage 6."""

from __future__ import annotations

import re
from typing import Iterable

from pydantic import BaseModel, Field

from app.statistics_engine import WeeklyReport

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)
_FINDING_ID_RE = re.compile(r"F-\d{4}-\d{2}-\d{2}-\d{2}")
_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_-])-?\d+(?:\.\d+)?(?![A-Za-z0-9_-])")

_BLOCKED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("diagnosis_or_disorder", re.compile(r"\b(depress(?:ed|ion|ive)?|anxiety|anxious|bipolar|disorder|diagnos(?:e|is|ed|ing)|autis(?:m|tic)|parkinson|schizophren|ptsd|syndrome|pathology|psychiatric|mental\s+illness|mental\s+health\s+condition)\b", re.IGNORECASE)),
    ("emotion_label", re.compile(r"\b(sad|sadness|happy|happiness|angry|anger|stressed|stress|upset|lonely|hopeless|irritable|mood\s+swing|feeling\s+(?:down|low|good|bad))\b", re.IGNORECASE)),
    ("causal_claim", re.compile(r"\b(caused\s+by|because\s+you\s+(?:are|have|slept|were)|due\s+to\s+your\s+(?:illness|depression|stress|health))\b", re.IGNORECASE)),
    ("medical_advice", re.compile(r"\b(see\s+a\s+doctor|seek\s+(?:medical|professional)\s+(?:help|attention|treatment)|consult\s+a\s+(?:clinician|therapist|psychiatrist|doctor)|take\s+medication|urgent\s+care|needs?\s+treatment)\b", re.IGNORECASE)),
)


class ExplanationResult(BaseModel):
    text: str
    used_fallback: bool
    failures: list[str] = Field(default_factory=list)
    cited_finding_ids: list[str] = Field(default_factory=list)
    raw_model_text: str = ""


def strip_think_blocks(raw_text: str) -> str:
    """Remove <think>...</think> reasoning blocks so they never reach UI or reports."""
    cleaned = _THINK_BLOCK_RE.sub("", raw_text)
    # Also strip unclosed <think> if model truncated mid-thought
    if "<think>" in cleaned.lower():
        idx = cleaned.lower().find("<think>")
        cleaned = cleaned[:idx]
    return cleaned.strip()


def _collect_allowed_values(report: WeeklyReport) -> tuple[set[str], set[str], list[float]]:
    allowed_ids = {f.finding_id for f in report.findings}
    allowed_dates = {report.week_start, report.week_end}
    for d in report.daily_summaries:
        allowed_dates.add(d.day_date)
    for fl in report.flags:
        allowed_dates.update(fl.flagged_days)
    for note in report.user_notes:
        if "day_date" in note:
            allowed_dates.add(str(note["day_date"]))

    allowed_numbers: list[float] = [
        float(report.usable_days_in_window),
        float(report.total_usable_minutes_in_window),
        float(report.gap_count_in_window),
        7.0,
        2.0,
        3.0,
        14.0,
    ]
    for f in report.findings:
        for val in f.numbers.values():
            if isinstance(val, (int, float)):
                allowed_numbers.append(float(val))
    for fl in report.flags:
        allowed_numbers.extend([
            fl.week_median,
            fl.baseline_median,
            fl.robust_spread,
            fl.max_robust_deviation,
            float(fl.flagged_day_count),
        ])
    for d in report.daily_summaries:
        allowed_numbers.append(d.usable_seconds)
        allowed_numbers.extend(d.medians.values())

    return allowed_ids, allowed_dates, allowed_numbers


def _number_matches(val: float, allowed: Iterable[float], tol: float = 0.25) -> bool:
    for a in allowed:
        if abs(val - a) <= tol or abs(val - round(a)) <= tol:
            return True
    return False


def validate_explanation(raw_model_text: str, report: WeeklyReport) -> ExplanationResult:
    """Validate LLM explanation against strict Stage 6 rules; fall back to template on any failure."""
    cleaned = strip_think_blocks(raw_model_text)
    failures: list[str] = []

    if not cleaned:
        failures.append("empty_reply")
        return ExplanationResult(
            text=report.template_narrative,
            used_fallback=True,
            failures=failures,
            raw_model_text=raw_model_text,
        )

    # Missing data rule
    if report.usable_days_in_window == 0 and "not enough data" not in cleaned.lower():
        failures.append("missing_data_must_say_not_enough_data")

    # Blocked clinical/diagnostic/emotion/causal/advice language
    for label, pattern in _BLOCKED_PATTERNS:
        if pattern.search(cleaned):
            failures.append(f"blocked_language:{label}")

    allowed_ids, allowed_dates, allowed_numbers = _collect_allowed_values(report)

    # Check every finding ID cited exists
    cited_ids = _FINDING_ID_RE.findall(cleaned)
    for cid in cited_ids:
        if cid not in allowed_ids:
            failures.append(f"unknown_finding_id:{cid}")

    # Every sentence must cite at least one valid finding ID (unless missing data)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    if not sentences:
        failures.append("no_sentences")
    else:
        for idx, sent in enumerate(sentences):
            if report.usable_days_in_window == 0 and "not enough data" in sent.lower():
                continue
            sent_ids = [i for i in _FINDING_ID_RE.findall(sent) if i in allowed_ids]
            if not sent_ids:
                failures.append(f"missing_citation_sentence_{idx + 1}")

    # Check every date against DB/report dates
    for dt in _DATE_RE.findall(cleaned):
        if dt not in allowed_dates:
            failures.append(f"ungrounded_date:{dt}")

    # Check every number (after masking finding IDs and dates)
    masked = _FINDING_ID_RE.sub(" ", cleaned)
    masked = _DATE_RE.sub(" ", masked)
    for num_str in _NUMBER_RE.findall(masked):
        try:
            num_val = float(num_str)
        except ValueError:
            continue
        if not _number_matches(num_val, allowed_numbers):
            failures.append(f"ungrounded_number:{num_str}")

    if failures:
        return ExplanationResult(
            text=report.template_narrative,
            used_fallback=True,
            failures=failures,
            cited_finding_ids=sorted(set(cited_ids)),
            raw_model_text=raw_model_text,
        )

    return ExplanationResult(
        text=cleaned,
        used_fallback=False,
        failures=[],
        cited_finding_ids=sorted(set(cited_ids)),
        raw_model_text=raw_model_text,
    )
