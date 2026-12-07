"""Encrypted SQLite storage using SQLCipher (sqlcipher3)."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
from pydantic import BaseModel
from sqlcipher3 import dbapi2 as sqlcipher

from app.audio_pipeline import GapEvent
from app.features import AcousticFeatures


class StoredUtterance(BaseModel):
    id: int
    timestamp: datetime
    duration_seconds: float
    language_mix: str
    detected_language: str
    transcript_confidence: float
    transcript_text: str
    features: AcousticFeatures


class EncryptedDatabase:
    """Thread-safe SQLCipher database wrapper."""

    def __init__(self, db_path: Path, hex_key: str) -> None:
        if not hex_key or len(hex_key) < 32:
            raise ValueError("Encryption key must be at least 32 characters.")
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._hex_key = hex_key
        self._lock = threading.Lock()
        self._conn = self._connect()
        self._init_schema()

    def _connect(self) -> sqlcipher.Connection:
        conn = sqlcipher.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlcipher.Row
        cur = conn.cursor()
        # Use raw key if 64 hex chars, else passphrase
        if len(self._hex_key) == 64 and all(c in "0123456789abcdefABCDEF" for c in self._hex_key):
            cur.execute(f"PRAGMA key = \"x'{self._hex_key}'\";")
        else:
            escaped = self._hex_key.replace("'", "''")
            cur.execute(f"PRAGMA key = '{escaped}';")
        cur.execute("PRAGMA cipher_compatibility = 4;")
        cur.execute("SELECT count(*) FROM sqlite_master;")
        cur.close()
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS utterances (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    duration_seconds REAL NOT NULL,
                    language_mix TEXT NOT NULL,
                    detected_language TEXT NOT NULL,
                    transcript_confidence REAL NOT NULL,
                    transcript_text TEXT NOT NULL,
                    speaking_pace_wpm REAL NOT NULL,
                    syllable_nuclei_per_sec REAL NOT NULL,
                    pause_count INTEGER NOT NULL,
                    pause_frequency_per_min REAL NOT NULL,
                    mean_pause_length_s REAL NOT NULL,
                    median_pause_length_s REAL NOT NULL,
                    pitch_variation_st REAL NOT NULL,
                    pitch_median_hz REAL NOT NULL,
                    pitch_std_hz REAL NOT NULL,
                    voiced_fraction REAL NOT NULL,
                    loudness_dbfs REAL NOT NULL,
                    noise_floor_dbfs REAL NOT NULL,
                    snr_db REAL NOT NULL,
                    audio_quality TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS gaps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reason TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT
                );

                CREATE TABLE IF NOT EXISTS enrolment (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    embedding_blob BLOB NOT NULL,
                    enrolment_seconds REAL NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    day_date TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    note_text TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS baselines (
                    language_mix TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    qualifying_days INTEGER NOT NULL,
                    baseline_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS flag_feedback (
                    flag_id TEXT PRIMARY KEY,
                    marked_wrong INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS weekly_reports (
                    report_id TEXT PRIMARY KEY,
                    week_start TEXT NOT NULL,
                    language_mix TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS report_feedback (
                    report_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    matched_experience TEXT NOT NULL,
                    note TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value;",
                (key, value),
            )
            self._conn.commit()

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._lock:
            row = self._conn.execute("SELECT value FROM app_settings WHERE key = ?;", (key,)).fetchone()
            return str(row["value"]) if row else default

    def save_enrolment(self, embedding: np.ndarray, enrolment_seconds: float) -> None:
        blob = embedding.astype(np.float32).tobytes()
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO enrolment (id, embedding_blob, enrolment_seconds, updated_at) "
                "VALUES (1, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "embedding_blob = excluded.embedding_blob, "
                "enrolment_seconds = excluded.enrolment_seconds, "
                "updated_at = excluded.updated_at;",
                (blob, float(enrolment_seconds), now),
            )
            self._conn.commit()

    def load_enrolment(self) -> Optional[tuple[np.ndarray, float]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT embedding_blob, enrolment_seconds FROM enrolment WHERE id = 1;"
            ).fetchone()
            if not row:
                return None
            vec = np.frombuffer(row["embedding_blob"], dtype=np.float32).copy()
            return vec, float(row["enrolment_seconds"])

    def clear_enrolment(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM enrolment;")
            self._conn.commit()

    def insert_utterance(
        self,
        timestamp: datetime,
        language_mix: str,
        detected_language: str,
        transcript_confidence: float,
        transcript_text: str,
        features: AcousticFeatures,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO utterances (
                    timestamp, duration_seconds, language_mix, detected_language,
                    transcript_confidence, transcript_text,
                    speaking_pace_wpm, syllable_nuclei_per_sec,
                    pause_count, pause_frequency_per_min, mean_pause_length_s, median_pause_length_s,
                    pitch_variation_st, pitch_median_hz, pitch_std_hz, voiced_fraction,
                    loudness_dbfs, noise_floor_dbfs, snr_db, audio_quality
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    timestamp.isoformat(),
                    features.duration_seconds,
                    language_mix,
                    detected_language,
                    transcript_confidence,
                    transcript_text,
                    features.speaking_pace_wpm,
                    features.syllable_nuclei_per_sec,
                    features.pause_count,
                    features.pause_frequency_per_min,
                    features.mean_pause_length_s,
                    features.median_pause_length_s,
                    features.pitch_variation_st,
                    features.pitch_median_hz,
                    features.pitch_std_hz,
                    features.voiced_fraction,
                    features.loudness_dbfs,
                    features.noise_floor_dbfs,
                    features.snr_db,
                    features.audio_quality,
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_utterances(self, limit: int = 100) -> list[StoredUtterance]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM utterances ORDER BY id DESC LIMIT ?;",
                (limit,),
            ).fetchall()

        results: list[StoredUtterance] = []
        for row in reversed(rows):
            feats = AcousticFeatures(
                duration_seconds=row["duration_seconds"],
                speaking_pace_wpm=row["speaking_pace_wpm"],
                syllable_nuclei_per_sec=row["syllable_nuclei_per_sec"],
                pause_count=row["pause_count"],
                pause_frequency_per_min=row["pause_frequency_per_min"],
                mean_pause_length_s=row["mean_pause_length_s"],
                median_pause_length_s=row["median_pause_length_s"],
                pitch_variation_st=row["pitch_variation_st"],
                pitch_median_hz=row["pitch_median_hz"],
                pitch_std_hz=row["pitch_std_hz"],
                voiced_fraction=row["voiced_fraction"],
                loudness_dbfs=row["loudness_dbfs"],
                noise_floor_dbfs=row["noise_floor_dbfs"],
                snr_db=row["snr_db"],
                audio_quality=row["audio_quality"],
            )
            results.append(
                StoredUtterance(
                    id=int(row["id"]),
                    timestamp=datetime.fromisoformat(row["timestamp"]),
                    duration_seconds=float(row["duration_seconds"]),
                    language_mix=str(row["language_mix"]),
                    detected_language=str(row["detected_language"]),
                    transcript_confidence=float(row["transcript_confidence"]),
                    transcript_text=str(row["transcript_text"]),
                    features=feats,
                )
            )
        return results

    def delete_utterance(self, utterance_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM utterances WHERE id = ?;", (utterance_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def export_all_json(self) -> str:
        utterances = [u.model_dump(mode="json") for u in self.list_utterances(limit=100000)]
        gaps = [g.model_dump(mode="json") for g in self.list_gaps()]
        payload: dict[str, Any] = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "utterances": utterances,
            "gaps": gaps,
        }
        return json.dumps(payload, indent=2)

    def insert_gap(self, reason: str, started_at: datetime, ended_at: Optional[datetime] = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO gaps (reason, started_at, ended_at) VALUES (?, ?, ?);",
                (reason, started_at.isoformat(), ended_at.isoformat() if ended_at else None),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def close_gap(self, gap_id: int, ended_at: datetime) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE gaps SET ended_at = ? WHERE id = ? AND ended_at IS NULL;",
                (ended_at.isoformat(), gap_id),
            )
            self._conn.commit()

    def list_gaps(self) -> list[GapEvent]:
        with self._lock:
            rows = self._conn.execute("SELECT reason, started_at, ended_at FROM gaps ORDER BY id ASC;").fetchall()
        return [
            GapEvent(
                reason=str(row["reason"]),
                started_at=datetime.fromisoformat(row["started_at"]),
                ended_at=datetime.fromisoformat(row["ended_at"]) if row["ended_at"] else None,
            )
            for row in rows
        ]

    def delete_everything(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                DELETE FROM utterances;
                DELETE FROM gaps;
                DELETE FROM enrolment;
                DELETE FROM app_settings;
                DELETE FROM user_notes;
                DELETE FROM baselines;
                DELETE FROM flag_feedback;
                DELETE FROM weekly_reports;
                DELETE FROM report_feedback;
                """
            )
            self._conn.commit()
            self._conn.execute("VACUUM;")

    # --- Stage 5 helpers ---

    def add_user_note(self, day_date: str, tag: str, note_text: str) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO user_notes (day_date, tag, note_text, created_at) VALUES (?, ?, ?, ?);",
                (day_date, tag, note_text, now),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_user_notes(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, day_date, tag, note_text, created_at FROM user_notes ORDER BY day_date DESC, id DESC;"
            ).fetchall()
        return [dict(r) for r in rows]

    def save_baseline(self, language_mix: str, qualifying_days: int, baseline_dict: dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(baseline_dict)
        with self._lock:
            self._conn.execute(
                "INSERT INTO baselines (language_mix, created_at, updated_at, qualifying_days, baseline_json) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(language_mix) DO UPDATE SET "
                "updated_at = excluded.updated_at, "
                "qualifying_days = excluded.qualifying_days, "
                "baseline_json = excluded.baseline_json;",
                (language_mix, now, now, qualifying_days, payload),
            )
            self._conn.commit()

    def load_baseline(self, language_mix: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT qualifying_days, baseline_json, updated_at FROM baselines WHERE language_mix = ?;",
                (language_mix,),
            ).fetchone()
        if not row:
            return None
        data = json.loads(row["baseline_json"])
        data["qualifying_days"] = int(row["qualifying_days"])
        data["updated_at"] = str(row["updated_at"])
        return data

    def set_flag_feedback(self, flag_id: str, marked_wrong: bool, reason: str = "") -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO flag_feedback (flag_id, marked_wrong, reason, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(flag_id) DO UPDATE SET "
                "marked_wrong = excluded.marked_wrong, "
                "reason = excluded.reason, "
                "updated_at = excluded.updated_at;",
                (flag_id, 1 if marked_wrong else 0, reason, now),
            )
            self._conn.commit()

    def get_flag_feedback(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT flag_id, marked_wrong, reason, updated_at FROM flag_feedback;").fetchall()
        return {
            str(r["flag_id"]): {
                "marked_wrong": bool(r["marked_wrong"]),
                "reason": str(r["reason"]),
                "updated_at": str(r["updated_at"]),
            }
            for r in rows
        }

    def save_weekly_report(self, report_id: str, week_start: str, language_mix: str, report_dict: dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO weekly_reports (report_id, week_start, language_mix, report_json, created_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(report_id) DO UPDATE SET "
                "report_json = excluded.report_json, "
                "created_at = excluded.created_at;",
                (report_id, week_start, language_mix, json.dumps(report_dict), now),
            )
            self._conn.commit()

    def list_weekly_reports(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT report_json FROM weekly_reports ORDER BY week_start DESC;"
            ).fetchall()
        return [json.loads(r["report_json"]) for r in rows]

    # --- Stage 7 report feedback ---

    def set_report_feedback(
        self,
        report_id: str,
        status: str,
        matched_experience: str,
        note: str = "",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO report_feedback (report_id, status, matched_experience, note, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(report_id) DO UPDATE SET "
                "status = excluded.status, "
                "matched_experience = excluded.matched_experience, "
                "note = excluded.note, "
                "updated_at = excluded.updated_at;",
                (report_id, status, matched_experience, note, now),
            )
            self._conn.commit()

    def get_report_feedback(self) -> dict[str, dict[str, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT report_id, status, matched_experience, note, updated_at FROM report_feedback;"
            ).fetchall()
        return {
            str(r["report_id"]): {
                "report_id": str(r["report_id"]),
                "status": str(r["status"]),
                "matched_experience": str(r["matched_experience"]),
                "note": str(r["note"]),
                "updated_at": str(r["updated_at"]),
            }
            for r in rows
        }
