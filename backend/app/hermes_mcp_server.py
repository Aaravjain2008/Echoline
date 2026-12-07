"""Read-only MCP stdio server exposing the 5 allowed tools for Hermes Agent.

Tools:
  - get_baseline_summary
  - get_week_features
  - get_flags
  - get_user_notes
  - get_data_coverage

Shell, web, messaging, and write operations are NOT exposed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from app.database import EncryptedDatabase
from app.statistics_engine import (
    BaselineConfig,
    BaselineSummary,
    compute_daily_summaries,
    generate_weekly_report,
)


def _open_db() -> EncryptedDatabase:
    db_path = Path(os.environ["VPM_DB_PATH"])
    db_key = os.environ["VPM_DB_KEY"]
    return EncryptedDatabase(db_path, db_key)


def _load_report(language_mix: str = "en", week_end_date: str | None = None) -> dict[str, Any]:
    db = _open_db()
    try:
        utterances = db.list_utterances(limit=100000)
        gaps = db.list_gaps()
        notes = db.list_user_notes()
        feedback = db.get_flag_feedback()
        raw_base = db.load_baseline(language_mix)
        existing_base = BaselineSummary.model_validate(raw_base) if raw_base else None
        report, _ = generate_weekly_report(
            utterances=utterances,
            gaps=gaps,
            user_notes=notes,
            flag_feedback=feedback,
            language_mix=language_mix,
            config=BaselineConfig(),
            existing_baseline=existing_base,
            week_end_date=week_end_date,
        )
        return report.model_dump(mode="json")
    finally:
        db.close()


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    lang = str(arguments.get("language_mix", "en"))
    week_end = arguments.get("week_end_date")
    db = _open_db()
    try:
        if name == "get_baseline_summary":
            raw = db.load_baseline(lang)
            if not raw:
                return {"status": "not_enough_data", "message": "No provisional baseline established yet."}
            return raw

        if name == "get_week_features":
            utterances = db.list_utterances(limit=100000)
            daily = compute_daily_summaries(utterances, language_mix=lang)
            return {"language_mix": lang, "daily_summaries": [d.model_dump(mode="json") for d in daily[-7:]]}

        if name == "get_flags":
            rep = _load_report(language_mix=lang, week_end_date=week_end)
            return {
                "report_id": rep["report_id"],
                "week_start": rep["week_start"],
                "week_end": rep["week_end"],
                "flags": rep["flags"],
                "findings": rep["findings"],
            }

        if name == "get_user_notes":
            return {"notes": db.list_user_notes()}

        if name == "get_data_coverage":
            rep = _load_report(language_mix=lang, week_end_date=week_end)
            return {
                "report_id": rep["report_id"],
                "week_start": rep["week_start"],
                "week_end": rep["week_end"],
                "usable_days_in_window": rep["usable_days_in_window"],
                "total_usable_minutes_in_window": rep["total_usable_minutes_in_window"],
                "gap_count_in_window": rep["gap_count_in_window"],
                "uncertainty_note": rep["uncertainty_note"],
                "still_learning": rep["still_learning"],
                "learning_reason": rep.get("learning_reason"),
            }

        raise ValueError(f"Unknown read-only tool: {name}")
    finally:
        db.close()


TOOL_DEFINITIONS = [
    {
        "name": "get_baseline_summary",
        "description": "Read-only: get the user's personal baseline medians and robust spreads for a language mix.",
        "inputSchema": {
            "type": "object",
            "properties": {"language_mix": {"type": "string", "default": "en"}},
        },
    },
    {
        "name": "get_week_features",
        "description": "Read-only: get daily feature medians for the most recent 7 days.",
        "inputSchema": {
            "type": "object",
            "properties": {"language_mix": {"type": "string", "default": "en"}},
        },
    },
    {
        "name": "get_flags",
        "description": "Read-only: get ID-tagged statistical flags and findings for the 1-week window.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "language_mix": {"type": "string", "default": "en"},
                "week_end_date": {"type": "string"},
            },
        },
    },
    {
        "name": "get_user_notes",
        "description": "Read-only: get user-entered context notes (illness, poor sleep, new microphone).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_data_coverage",
        "description": "Read-only: get usable speech days, minutes, logged gaps, and uncertainty note.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "language_mix": {"type": "string", "default": "en"},
                "week_end_date": {"type": "string"},
            },
        },
    },
]


def main() -> None:
    """Minimal MCP JSON-RPC 2.0 stdio server."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req = json.loads(line)
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "vpm_readonly", "version": "0.1.0"},
            }
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            result = {"tools": TOOL_DEFINITIONS}
        elif method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments") or {}
            try:
                payload = call_tool(tool_name, args)
                result = {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": False}
            except Exception as exc:
                result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        else:
            if req_id is None:
                continue
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}) + "\n")
            sys.stdout.flush()
            continue

        if req_id is not None:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
