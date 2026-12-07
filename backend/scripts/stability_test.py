"""Stage 4 stability, memory-leak, CPU, and battery soak test.

Usage:
  uv run python scripts/stability_test.py --seconds 15   # quick verification
  uv run python scripts/stability_test.py --hours 24     # full 24-hour unattended soak
"""

from __future__ import annotations

import argparse
import os
import resource
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.audio_pipeline import FRAME_SAMPLES, SAMPLE_RATE, SileroVADSegmenter  # noqa: E402
from app.database import EncryptedDatabase  # noqa: E402
from app.features import extract_acoustic_features  # noqa: E402


def _rss_mb() -> float:
    # macOS ru_maxrss is in bytes
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024.0 * 1024.0)


def _battery_summary() -> str:
    try:
        out = subprocess.check_output(["pmset", "-g", "batt"], text=True, stderr=subprocess.DEVNULL)
        return " | ".join(line.strip() for line in out.splitlines() if line.strip())
    except Exception:
        return "pmset unavailable"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Stage 4 VAD + SQLCipher stability soak test.")
    parser.add_argument("--seconds", type=float, default=None, help="Run duration in seconds")
    parser.add_argument("--hours", type=float, default=None, help="Run duration in hours (e.g. 24)")
    args = parser.parse_args()

    duration_s = args.seconds if args.seconds is not None else ((args.hours or 0.0) * 3600.0 or 15.0)

    with tempfile.TemporaryDirectory() as tmp:
        db = EncryptedDatabase(Path(tmp) / "soak.db", secrets.token_hex(32))
        vad = SileroVADSegmenter()
        rng = np.random.default_rng(7)

        start_wall = time.monotonic()
        start_cpu = time.process_time()
        start_rss = _rss_mb()
        start_batt = _battery_summary()

        frames_processed = 0
        db_writes = 0
        next_db_write = start_wall + 2.0

        while True:
            now = time.monotonic()
            if now - start_wall >= duration_s:
                break

            # Simulate 32ms 16kHz frame at real-time cadence
            frame = rng.normal(0.0, 0.002, size=FRAME_SAMPLES).astype(np.float32)
            vad.process_frame(frame)
            frames_processed += 1

            if now >= next_db_write:
                feats = extract_acoustic_features(np.zeros(SAMPLE_RATE, dtype=np.float32), word_count=0)
                db.insert_utterance(
                    timestamp=datetime.now(timezone.utc),
                    language_mix="en",
                    detected_language="en",
                    transcript_confidence=0.0,
                    transcript_text="",
                    features=feats,
                )
                db_writes += 1
                next_db_write = now + 2.0

            time.sleep(0.032)

        elapsed = max(0.001, time.monotonic() - start_wall)
        cpu_used = time.process_time() - start_cpu
        cpu_pct = (cpu_used / elapsed) * 100.0
        end_rss = _rss_mb()
        end_batt = _battery_summary()
        db.close()

        print(f"Stability soak complete: elapsed={elapsed:.2f}s | frames={frames_processed} | db_writes={db_writes}")
        print(f"CPU utilization: {cpu_pct:.2f}% | Max RSS: start={start_rss:.1f} MB -> end={end_rss:.1f} MB (delta={end_rss - start_rss:+.1f} MB)")
        print(f"Battery start: {start_batt}")
        print(f"Battery end:   {end_batt}")


if __name__ == "__main__":
    main()
