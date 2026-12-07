"""Stage 6 explanation layer using Hermes Agent + Ollama (deepseek-r1:8b-64k, >= 64k context)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from app.hallucination_guard import ExplanationResult, validate_explanation
from app.statistics_engine import WeeklyReport

HERMES_BIN = Path.home() / ".local" / "bin" / "hermes"


def ensure_hermes_profile(
    hermes_home: Path,
    db_path: Path,
    db_key: str,
    backend_dir: Path,
    model_name: str = "deepseek-r1:8b-64k",
) -> Path:
    """Write an isolated Hermes config with memory disabled and ONLY vpm_readonly MCP tools."""
    hermes_home.mkdir(parents=True, exist_ok=True)
    config_path = hermes_home / "config.yaml"
    python_bin = sys.executable

    config_text = f"""_config_version: 56
model:
  default: "{model_name}"
  provider: "custom"
  base_url: "http://127.0.0.1:11434/v1"
  api_key: "ollama"
  context_length: 65536
agent:
  reasoning_effort: "none"
  max_turns: 6
memory:
  memory_enabled: false
  user_profile_enabled: false
platform_toolsets:
  cli: []
mcp_servers:
  vpm_readonly:
    command: "{python_bin}"
    args: ["-m", "app.hermes_mcp_server"]
    cwd: "{backend_dir}"
    env:
      VPM_DB_PATH: "{db_path}"
      VPM_DB_KEY: "{db_key}"
"""
    config_path.write_text(config_text, encoding="utf-8")
    return config_path


def _build_prompt(report: WeeklyReport) -> str:
    findings_json = [f.model_dump(mode="json") for f in report.findings]
    return (
        "You are explaining a 1-week voice pattern summary for a local research prototype. "
        "First call your read-only tools (get_flags, get_data_coverage, get_baseline_summary, get_user_notes) "
        f"for language_mix='{report.language_mix}' and week_end_date='{report.week_end}'. "
        "STRICT RULES:\n"
        "1. Every sentence about the user MUST cite a finding ID in brackets like [F-2026-11-21-01].\n"
        "2. Use ONLY numbers, dates, and IDs present in the tool outputs or structured findings below.\n"
        "3. Do NOT diagnose, name emotions or disorders, state causes as fact, or give medical advice.\n"
        "4. If data is missing or usable_days_in_window == 0, say 'not enough data'.\n"
        "5. Output 2 to 4 concise plain-text sentences. No markdown headings or <think> tags.\n\n"
        f"Structured findings ({report.report_id}): {findings_json}"
    )


def explain_report_with_hermes(
    report: WeeklyReport,
    db_path: Path,
    db_key: str,
    state_dir: Path,
    backend_dir: Path,
    timeout_seconds: int = 240,
    model_name: str = "deepseek-r1:8b-64k",
) -> ExplanationResult:
    """Invoke Hermes Agent with deepseek-r1:8b-64k and validate output against hallucination guard."""
    if not HERMES_BIN.exists():
        return ExplanationResult(
            text=report.template_narrative,
            used_fallback=True,
            failures=["hermes_cli_not_installed"],
        )

    hermes_home = state_dir / "hermes_home"
    ensure_hermes_profile(
        hermes_home=hermes_home,
        db_path=db_path,
        db_key=db_key,
        backend_dir=backend_dir,
        model_name=model_name,
    )

    prompt = _build_prompt(report)
    env = os.environ.copy()
    env["HERMES_HOME"] = str(hermes_home)

    try:
        proc = subprocess.run(
            [
                str(HERMES_BIN),
                "chat",
                "-q",
                prompt,
                "--oneshot",
                "-Q",
                "--ignore-rules",
                "--max-turns",
                "6",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        raw_out = proc.stdout.strip()
        # Strip trailing Hermes session_id footer if present
        lines = [ln for ln in raw_out.splitlines() if not ln.startswith("session_id:")]
        cleaned_out = "\n".join(lines).strip()
        if proc.returncode != 0 and not cleaned_out:
            return ExplanationResult(
                text=report.template_narrative,
                used_fallback=True,
                failures=[f"hermes_exit_{proc.returncode}"],
                raw_model_text=proc.stderr[:500],
            )
        return validate_explanation(cleaned_out, report)
    except subprocess.TimeoutExpired:
        return ExplanationResult(
            text=report.template_narrative,
            used_fallback=True,
            failures=["hermes_timeout"],
        )
    except Exception as exc:
        return ExplanationResult(
            text=report.template_narrative,
            used_fallback=True,
            failures=[f"hermes_error:{type(exc).__name__}"],
        )
