"""Tests for Stage 2 local FastAPI service and gap logging."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.audio_pipeline import HeartbeatGapTracker
from app.main import ListeningState, ServiceState, create_app


def make_client(tmp_path: Path) -> tuple[TestClient, str, ServiceState]:
    state = ServiceState(
        token="test-local-token-12345",
        state_dir=tmp_path / "state",
        enable_audio_capture=False,
    )
    app = create_app(state)
    return TestClient(app), state.token, state


def test_health_is_accessible_without_token(tmp_path: Path) -> None:
    client, _, _ = make_client(tmp_path)
    with client:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "stage": 7, "version": "0.7.0-selftest-frozen"}


def test_status_requires_valid_bearer_token(tmp_path: Path) -> None:
    client, token, _ = make_client(tmp_path)
    with client:
        assert client.get("/v1/status").status_code == 401
        assert client.get("/v1/status", headers={"Authorization": "Bearer wrong"}).status_code == 401

        resp = client.get("/v1/status", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["listening_state"] == ListeningState.LISTENING.value
        assert body["learning_day"] == 1
        assert body["consent_given"] is False
        assert body["enrolled"] is False


def test_consent_pause_resume_and_sleep_gaps(tmp_path: Path) -> None:
    client, token, _ = make_client(tmp_path)
    headers = {"Authorization": f"Bearer {token}"}
    with client:
        consent_resp = client.post("/v1/consent", headers=headers)
        assert consent_resp.status_code == 200
        assert consent_resp.json()["consent_given"] is True

        pause_resp = client.post("/v1/control/pause", headers=headers)
        assert pause_resp.status_code == 200
        assert pause_resp.json()["listening_state"] == ListeningState.PAUSED.value
        assert pause_resp.json()["gap_count"] == 1

        resume_resp = client.post("/v1/control/resume", headers=headers)
        assert resume_resp.status_code == 200
        assert resume_resp.json()["listening_state"] == ListeningState.LISTENING.value

        sleep_resp = client.post("/v1/gaps/sleep", headers=headers)
        assert sleep_resp.status_code == 200
        assert sleep_resp.json()["gap_count"] == 2

        wake_resp = client.post("/v1/gaps/wake", headers=headers)
        assert wake_resp.status_code == 200

        gaps = client.get("/v1/gaps", headers=headers).json()
        assert len(gaps) == 2
        assert gaps[0]["reason"] == "user_pause"
        assert gaps[0]["ended_at"] is not None
        assert gaps[1]["reason"] == "sleep"
        assert gaps[1]["ended_at"] is not None


def test_crash_gap_detected_from_unclean_heartbeat(tmp_path: Path) -> None:
    state_dir = tmp_path / "crash_state"
    tracker = HeartbeatGapTracker(state_dir)
    tracker.write_heartbeat(clean_shutdown=False)

    state = ServiceState(token="t", state_dir=state_dir, enable_audio_capture=False)
    app = create_app(state)
    with TestClient(app) as client:
        gaps = client.get("/v1/gaps", headers={"Authorization": "Bearer t"}).json()
        assert len(gaps) == 1
        assert gaps[0]["reason"] == "crash"
        assert gaps[0]["ended_at"] is not None
