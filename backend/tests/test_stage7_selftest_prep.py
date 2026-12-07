"""Stage 7 tests: daily data-quality view, report feedback, and local-only health check."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import ServiceState, create_app


def test_stage7_daily_quality_report_feedback_and_health(tmp_path: Path) -> None:
    state = ServiceState(
        token="stage7-token",
        db_key=secrets.token_hex(32),
        state_dir=tmp_path / "stage7_state",
        enable_audio_capture=False,
        enable_scheduler=False,
    )
    headers = {"Authorization": "Bearer stage7-token"}

    with TestClient(create_app(state)) as client:
        reports = client.post("/v1/demo/simulate", headers=headers).json()
        rep_id = reports[2]["report_id"]

        # Log a gap so daily quality shows gap causes
        client.post("/v1/control/pause", headers=headers)
        client.post("/v1/control/resume", headers=headers)

        dq = client.get("/v1/quality/daily", headers=headers)
        assert dq.status_code == 200
        dq_body = dq.json()
        assert len(dq_body["days"]) >= 21
        assert any("user_pause" in d["gap_reasons"] for d in dq_body["days"])
        assert dq_body["days"][0]["mean_snr_db"] > 0.0

        # Submit report feedback (wrong/unclear + matched experience)
        fb = client.post(
            f"/v1/reports/weekly/{rep_id}/feedback",
            headers=headers,
            json={"status": "unclear", "matched_experience": "did_not_match", "note": "Was in a noisy room"},
        )
        assert fb.status_code == 200
        all_fb = client.get("/v1/reports/weekly/feedback", headers=headers).json()
        assert all_fb[rep_id]["status"] == "unclear"
        assert all_fb[rep_id]["matched_experience"] == "did_not_match"

        # Local-only health check
        health = client.get("/v1/health/local", headers=headers)
        assert health.status_code == 200
        h_body = health.json()
        assert h_body["free_disk_gb"] > 0.0
        assert h_body["low_storage_warning"] is False

        # Simulate unexpected crash gap -> health check must warn
        state.db.insert_gap("crash", datetime.now(timezone.utc), datetime.now(timezone.utc))
        health2 = client.get("/v1/health/local", headers=headers).json()
        assert health2["listening_unexpectedly_stopped"] is True
        assert any("crash" in w.lower() for w in health2["warnings"])
