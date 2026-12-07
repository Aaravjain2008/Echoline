"""Stage 4 tests: SQLCipher encryption, privacy controls, and zero-network-use verification."""

from __future__ import annotations

import json
import secrets
import socket
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlcipher3 import dbapi2 as sqlcipher

from app.audio_pipeline import FRAME_SAMPLES, SAMPLE_RATE, SileroVADSegmenter
from app.database import EncryptedDatabase
from app.features import extract_acoustic_features
from app.main import ServiceState, create_app


def test_sqlcipher_encrypts_at_rest_and_blocks_wrong_key(tmp_path: Path) -> None:
    db_path = tmp_path / "encrypted.db"
    key = secrets.token_hex(32)
    db = EncryptedDatabase(db_path, key)
    db.set_setting("consent_given", "1")
    db.close()

    # Plain sqlite3 must fail to read encrypted file
    plain_conn = sqlite3.connect(str(db_path))
    with pytest.raises(sqlite3.DatabaseError):
        plain_conn.execute("SELECT * FROM sqlite_master;").fetchall()
    plain_conn.close()

    # Wrong SQLCipher key must fail
    wrong_key = secrets.token_hex(32)
    with pytest.raises(sqlcipher.DatabaseError):
        EncryptedDatabase(db_path, wrong_key)

    # Correct key succeeds
    db2 = EncryptedDatabase(db_path, key)
    assert db2.get_setting("consent_given") == "1"
    db2.close()


def test_privacy_view_export_delete_and_delete_everything(tmp_path: Path) -> None:
    state = ServiceState(
        token="privacy-test-token",
        db_key=secrets.token_hex(32),
        state_dir=tmp_path / "state",
        enable_audio_capture=False,
    )
    app = create_app(state)
    headers = {"Authorization": "Bearer privacy-test-token"}

    with TestClient(app) as client:
        client.post("/v1/consent", headers=headers)
        t = np.linspace(0, 1.5, int(SAMPLE_RATE * 1.5), endpoint=False, dtype=np.float32)
        tone = 0.2 * np.sin(2.0 * np.pi * 160.0 * t)
        feats = extract_acoustic_features(tone, word_count=4)
        u_id = state.db.insert_utterance(
            timestamp=datetime.now(timezone.utc),
            language_mix="en",
            detected_language="en",
            transcript_confidence=0.91,
            transcript_text="Sample local utterance.",
            features=feats,
        )

        # View transcripts
        rows = client.get("/v1/privacy/transcripts", headers=headers).json()
        assert len(rows) == 1
        assert rows[0]["id"] == u_id
        assert rows[0]["transcript_text"] == "Sample local utterance."

        # Export JSON
        exported = json.loads(client.get("/v1/privacy/export", headers=headers).text)
        assert len(exported["utterances"]) == 1

        # Delete single transcript
        del_resp = client.delete(f"/v1/privacy/transcripts/{u_id}", headers=headers)
        assert del_resp.status_code == 200
        assert client.get("/v1/privacy/transcripts", headers=headers).json() == []

        # Re-insert and test "Delete Everything"
        state.db.insert_utterance(
            timestamp=datetime.now(timezone.utc),
            language_mix="en",
            detected_language="en",
            transcript_confidence=0.88,
            transcript_text="Another utterance.",
            features=feats,
        )
        nuke_resp = client.delete("/v1/privacy/everything", headers=headers)
        assert nuke_resp.status_code == 200
        body = nuke_resp.json()
        assert body["consent_given"] is False
        assert body["enrolled"] is False
        assert body["stored_utterance_count"] == 0
        assert client.get("/v1/privacy/transcripts", headers=headers).json() == []


def test_zero_outbound_network_connections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify no non-loopback network connections are attempted during pipeline execution."""
    blocked_targets: list[object] = []
    orig_connect = socket.socket.connect

    def guarded_connect(self: socket.socket, address: object) -> None:
        host = address[0] if isinstance(address, tuple) and address else str(address)
        if host not in ("127.0.0.1", "::1", "localhost") and not str(host).startswith("/"):
            blocked_targets.append(address)
            raise RuntimeError(f"Outbound network blocked in offline privacy test: {address}")
        return orig_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)

    state = ServiceState(
        token="offline-token",
        db_key=secrets.token_hex(32),
        state_dir=tmp_path / "offline_state",
        enable_audio_capture=False,
    )
    app = create_app(state)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        vad = SileroVADSegmenter()
        frame = np.zeros(FRAME_SAMPLES, dtype=np.float32)
        assert vad.process_frame(frame) is None
        feats = extract_acoustic_features(np.zeros(SAMPLE_RATE, dtype=np.float32), word_count=0)
        state.db.insert_utterance(
            timestamp=datetime.now(timezone.utc),
            language_mix="en",
            detected_language="en",
            transcript_confidence=0.0,
            transcript_text="",
            features=feats,
        )

    assert blocked_targets == []
