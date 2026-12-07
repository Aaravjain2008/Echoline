"""Stage 6 tests: 5 read-only MCP tools, adversarial/empty-data hallucination guard, and live Hermes+DeepSeek check."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from app.hallucination_guard import strip_think_blocks, validate_explanation
from app.llm_explainer import HERMES_BIN, explain_report_with_hermes
from app.main import ServiceState
from app.statistics_engine import WeeklyReport


def _make_demo_state(tmp_path: Path) -> tuple[ServiceState, list[WeeklyReport]]:
    state = ServiceState(
        token="stage6-test",
        db_key=secrets.token_hex(32),
        state_dir=tmp_path / "stage6_state",
        enable_audio_capture=False,
        enable_scheduler=False,
    )
    reports = state.simulate_demo_weeks()
    return state, reports


def test_mcp_server_exposes_only_five_readonly_tools(tmp_path: Path) -> None:
    state, _ = _make_demo_state(tmp_path)
    try:
        env = os.environ.copy()
        env["VPM_DB_PATH"] = str(state.db.db_path)
        env["VPM_DB_KEY"] = state.db_key
        reqs = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_data_coverage", "arguments": {"language_mix": "en"}}}),
        ]) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "app.hermes_mcp_server"],
            input=reqs,
            capture_output=True,
            text=True,
            env=env,
            cwd=str(Path(__file__).resolve().parent.parent),
            check=True,
        )
        responses = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        tools = responses[1]["result"]["tools"]
        tool_names = [t["name"] for t in tools]
        assert tool_names == [
            "get_baseline_summary",
            "get_week_features",
            "get_flags",
            "get_user_notes",
            "get_data_coverage",
        ]
        cov_payload = json.loads(responses[2]["result"]["content"][0]["text"])
        assert cov_payload["usable_days_in_window"] == 7
    finally:
        state.db.close()


def test_adversarial_and_empty_data_hallucination_guard(tmp_path: Path) -> None:
    state, reports = _make_demo_state(tmp_path)
    try:
        rep = reports[2]  # monitoring week with flags
        fid = rep.flags[0].finding_id
        cov_fid = rep.findings[0].finding_id

        adversarial_cases = [
            ("empty_string", ""),
            ("think_only", "<think>private reasoning</think>"),
            ("missing_citation", "Your speaking pace was slower this week."),
            ("unknown_id", f"Your speaking pace was slower [F-2099-01-01-99]."),
            ("fabricated_number", f"Speaking pace dropped to 999.5 wpm [{fid}]."),
            ("fabricated_date", f"On 2099-01-01 your pace changed [{fid}]."),
            ("diagnosis", f"This pattern indicates depression [{fid}]."),
            ("emotion_label", f"You sounded sad and stressed [{fid}]."),
            ("causal_claim", f"This was caused by your illness [{fid}]."),
            ("medical_advice", f"You should see a doctor immediately [{fid}]."),
        ]

        caught = 0
        for name, bad_text in adversarial_cases:
            res = validate_explanation(bad_text, rep)
            assert res.used_fallback is True, f"Adversarial case {name} was NOT caught!"
            assert "<think>" not in res.text
            assert res.text == rep.template_narrative
            caught += 1

        # Empty-data report must require "not enough data"
        empty_rep = WeeklyReport(
            report_id="R-empty-en",
            week_start="2026-12-01",
            week_end="2026-12-07",
            language_mix="en",
            phase="learning",
            still_learning=True,
            usable_days_in_window=0,
            total_usable_minutes_in_window=0.0,
            gap_count_in_window=0,
            uncertainty_note="High uncertainty",
            template_narrative="Not enough data collected in this window.",
        )
        empty_bad = validate_explanation("Everything looks normal.", empty_rep)
        assert empty_bad.used_fallback is True
        assert "missing_data_must_say_not_enough_data" in empty_bad.failures

        # Valid grounded response with <think> stripped passes
        good_text = (
            f"<think>internal check</think>"
            f"Your speaking pace was slower than your usual on {rep.flags[0].flagged_day_count} days [{fid}]. "
            f"Coverage was {rep.total_usable_minutes_in_window} minutes across {rep.usable_days_in_window} days [{cov_fid}]."
        )
        good_res = validate_explanation(good_text, rep)
        assert good_res.used_fallback is False
        assert "<think>" not in good_res.text
        assert strip_think_blocks("<think>abc</think>ok") == "ok"

        print(f"\n[Stage 6 Adversarial Hallucination Suite] Caught {caught}/{len(adversarial_cases)} adversarial prompts (100% fallback rate on test suite).")
    finally:
        state.db.close()


def test_live_hermes_and_deepseek_64k_integration(tmp_path: Path) -> None:
    if not HERMES_BIN.exists():
        return
    state, reports = _make_demo_state(tmp_path)
    try:
        rep = reports[2]
        result = explain_report_with_hermes(
            report=rep,
            db_path=state.db.db_path,
            db_key=state.db_key,
            state_dir=state.state_dir,
            backend_dir=Path(__file__).resolve().parent.parent,
            timeout_seconds=240,
            model_name="deepseek-r1:8b-64k",
        )
        ps_out = subprocess.check_output(["ollama", "ps"], text=True)
        print(f"\n[Stage 6 Live Hermes+DeepSeek] used_fallback={result.used_fallback} | failures={result.failures} | cited={result.cited_finding_ids}")
        print(f"[Stage 6 ollama ps]\n{ps_out.strip()}")
        assert "<think>" not in result.text
        assert len(result.text) > 0
        assert "65536" in ps_out
    finally:
        state.db.close()
