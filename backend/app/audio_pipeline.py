"""Stage 2 local audio pipeline: microphone capture, Silero VAD, SpeechBrain speaker verification, and gap logging.

Raw audio is processed strictly in memory and discarded immediately after verification.
Other or uncertain speakers are discarded without storing text or features.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import torch
from pydantic import BaseModel, Field
from silero_vad import load_silero_vad
from speechbrain.inference.speaker import EncoderClassifier

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512  # 32 ms at 16 kHz (required by Silero VAD v5)


class GapEvent(BaseModel):
    reason: str
    started_at: datetime
    ended_at: Optional[datetime] = None


class VerificationResult(BaseModel):
    accepted: bool
    similarity: float
    duration_seconds: float
    reason: str


class PipelineStats(BaseModel):
    consent_given: bool = False
    enrolled: bool = False
    enrolment_seconds: float = 0.0
    similarity_threshold: float = 0.50
    vad_threshold: float = 0.50
    mic_available: bool = True
    accepted_segments: int = 0
    discarded_segments: int = 0
    usable_speech_seconds_today: float = 0.0
    last_similarity: Optional[float] = None
    last_decision: Optional[str] = None
    voice_level: float = Field(default=0.0, ge=0.0, le=1.0)


@dataclass
class VADConfig:
    threshold: float = 0.50
    min_speech_seconds: float = 0.60
    hangover_seconds: float = 0.40
    max_utterance_seconds: float = 20.0


class SileroVADSegmenter:
    """Streaming 16 kHz / 512-sample frame VAD using Silero ONNX."""

    def __init__(self, config: Optional[VADConfig] = None) -> None:
        self.config = config or VADConfig()
        self.model = load_silero_vad(onnx=True)
        self._in_speech = False
        self._frames: list[np.ndarray] = []
        self._silence_frames = 0
        self._hangover_limit = max(1, int(self.config.hangover_seconds * SAMPLE_RATE / FRAME_SAMPLES))
        self._min_frames = max(1, int(self.config.min_speech_seconds * SAMPLE_RATE / FRAME_SAMPLES))
        self._max_frames = max(self._min_frames + 1, int(self.config.max_utterance_seconds * SAMPLE_RATE / FRAME_SAMPLES))

    def reset(self) -> None:
        self._in_speech = False
        self._frames.clear()
        self._silence_frames = 0
        if hasattr(self.model, "reset_states"):
            self.model.reset_states()

    def process_frame(self, frame: np.ndarray) -> Optional[np.ndarray]:
        """Process one 512-sample float32 mono frame. Returns complete utterance audio or None."""
        if frame.shape[0] != FRAME_SAMPLES:
            raise ValueError(f"Expected {FRAME_SAMPLES} samples, got {frame.shape[0]}")

        tensor = torch.from_numpy(frame.astype(np.float32, copy=False))
        prob = float(self.model(tensor, SAMPLE_RATE).item())
        is_speech = prob >= self.config.threshold

        if is_speech:
            self._in_speech = True
            self._silence_frames = 0
            self._frames.append(frame.copy())
            if len(self._frames) >= self._max_frames:
                return self._flush()
            return None

        if self._in_speech:
            self._frames.append(frame.copy())
            self._silence_frames += 1
            if self._silence_frames >= self._hangover_limit:
                return self._flush()

        return None

    def flush_pending(self) -> Optional[np.ndarray]:
        if not self._frames:
            return None
        return self._flush()

    def _flush(self) -> Optional[np.ndarray]:
        frames = self._frames
        self._frames = []
        self._in_speech = False
        self._silence_frames = 0
        if len(frames) < self._min_frames:
            frames.clear()
            return None
        audio = np.concatenate(frames)
        frames.clear()
        return audio


class SpeakerVerifier:
    """On-device speaker verification using SpeechBrain ECAPA-TDNN (VoxCeleb)."""

    def __init__(self, model_dir: Path, similarity_threshold: float = 0.50) -> None:
        self.model_dir = model_dir
        self.similarity_threshold = similarity_threshold
        self._classifier: Optional[EncoderClassifier] = None
        self._enrolled_embedding: Optional[np.ndarray] = None
        self._lock = threading.Lock()

    def load(self) -> None:
        if self._classifier is None:
            self._classifier = EncoderClassifier.from_hparams(
                source=str(self.model_dir),
                savedir=str(self.model_dir),
                run_opts={"device": "cpu"},
            )

    @property
    def is_enrolled(self) -> bool:
        return self._enrolled_embedding is not None

    def clear_enrolment(self) -> None:
        with self._lock:
            self._enrolled_embedding = None

    def compute_embedding(self, audio_16k: np.ndarray) -> np.ndarray:
        self.load()
        assert self._classifier is not None
        if audio_16k.ndim != 1:
            audio_16k = audio_16k.reshape(-1)
        tensor = torch.from_numpy(audio_16k.astype(np.float32, copy=False)).unsqueeze(0)
        with torch.no_grad():
            emb = self._classifier.encode_batch(tensor)
        vec = emb.squeeze().cpu().numpy().astype(np.float32)
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec = vec / norm
        return vec

    def enroll(self, audio_segments: list[np.ndarray]) -> float:
        """Enroll user from one or more 16 kHz mono speech segments. Returns total voiced seconds."""
        if not audio_segments:
            raise ValueError("At least one speech segment is required for enrolment.")
        embeddings: list[np.ndarray] = []
        total_samples = 0
        for seg in audio_segments:
            if seg.shape[0] < int(0.5 * SAMPLE_RATE):
                continue
            embeddings.append(self.compute_embedding(seg))
            total_samples += seg.shape[0]

        if not embeddings or total_samples < int(2.0 * SAMPLE_RATE):
            raise ValueError("Need at least 2.0 seconds of clear speech to enrol.")

        centroid = np.mean(np.stack(embeddings, axis=0), axis=0)
        norm = float(np.linalg.norm(centroid))
        if norm > 0:
            centroid = centroid / norm

        with self._lock:
            self._enrolled_embedding = centroid.astype(np.float32)
        return total_samples / float(SAMPLE_RATE)

    def verify(self, audio_16k: np.ndarray) -> VerificationResult:
        duration = audio_16k.shape[0] / float(SAMPLE_RATE)
        with self._lock:
            enrolled = self._enrolled_embedding
        if enrolled is None:
            return VerificationResult(
                accepted=False,
                similarity=0.0,
                duration_seconds=duration,
                reason="not_enrolled",
            )

        emb = self.compute_embedding(audio_16k)
        similarity = float(np.dot(emb, enrolled))
        accepted = similarity >= self.similarity_threshold
        return VerificationResult(
            accepted=accepted,
            similarity=similarity,
            duration_seconds=duration,
            reason="enrolled_user" if accepted else "other_or_uncertain_discarded",
        )


class HeartbeatGapTracker:
    """Tracks unclean shutdowns (crash) via a lightweight local timestamp file."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.heartbeat_path = self.state_dir / "heartbeat.json"

    def startup_check(self) -> Optional[GapEvent]:
        now = datetime.now(timezone.utc)
        crash_gap: Optional[GapEvent] = None
        if self.heartbeat_path.exists():
            try:
                data = json.loads(self.heartbeat_path.read_text(encoding="utf-8"))
                if not data.get("clean_shutdown", True) and "last_seen" in data:
                    last_seen = datetime.fromisoformat(data["last_seen"])
                    crash_gap = GapEvent(reason="crash", started_at=last_seen, ended_at=now)
            except Exception:
                pass
        self.write_heartbeat(clean_shutdown=False)
        return crash_gap

    def write_heartbeat(self, clean_shutdown: bool = False) -> None:
        payload = {
            "last_seen": datetime.now(timezone.utc).isoformat(),
            "clean_shutdown": clean_shutdown,
        }
        self.heartbeat_path.write_text(json.dumps(payload), encoding="utf-8")


class AudioCaptureManager:
    """Manages continuous sounddevice microphone stream + VAD + speaker verification."""

    def __init__(
        self,
        verifier: SpeakerVerifier,
        vad: SileroVADSegmenter,
        on_gap_open: Callable[[str], None],
        on_gap_close: Callable[[str], None],
        on_verified_segment: Callable[[VerificationResult, np.ndarray], None],
        on_discarded_segment: Callable[[VerificationResult], None],
        on_voice_level: Callable[[float], None],
    ) -> None:
        self.verifier = verifier
        self.vad = vad
        self.on_gap_open = on_gap_open
        self.on_gap_close = on_gap_close
        self.on_verified_segment = on_verified_segment
        self.on_discarded_segment = on_discarded_segment
        self.on_voice_level = on_voice_level

        self._running = False
        self._paused = False
        self._enrolling = False
        self._enrol_buffer: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = paused
            if paused:
                self.vad.reset()
                self.on_voice_level(0.0)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="vpm-audio-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def record_enrolment_clip(self, duration_seconds: float = 5.0) -> list[np.ndarray]:
        """Collect voiced frames from the active mic stream (or a temporary stream) for enrolment."""
        import sounddevice as sd

        frames: list[np.ndarray] = []
        target_samples = int(duration_seconds * SAMPLE_RATE)
        recorded = sd.rec(target_samples, samplerate=SAMPLE_RATE, channels=1, dtype="float32")
        sd.wait()
        mono = recorded.reshape(-1)

        # Run VAD over the recorded enrolment clip to extract only voiced frames
        temp_vad = SileroVADSegmenter(VADConfig(threshold=0.45, min_speech_seconds=0.5, hangover_seconds=0.3))
        for start in range(0, len(mono) - FRAME_SAMPLES + 1, FRAME_SAMPLES):
            chunk = mono[start : start + FRAME_SAMPLES]
            seg = temp_vad.process_frame(chunk)
            if seg is not None:
                frames.append(seg)
        tail = temp_vad.flush_pending()
        if tail is not None:
            frames.append(tail)

        # Discard raw recording buffer immediately
        mono[:] = 0.0
        return frames

    def _run_loop(self) -> None:
        import sounddevice as sd

        mic_gap_open = False
        while self._running:
            try:
                with sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="float32",
                    blocksize=FRAME_SAMPLES,
                ) as stream:
                    if mic_gap_open:
                        self.on_gap_close("no_microphone")
                        mic_gap_open = False

                    while self._running:
                        data, overflowed = stream.read(FRAME_SAMPLES)
                        if overflowed:
                            continue
                        with self._lock:
                            paused = self._paused
                        if paused:
                            time.sleep(0.05)
                            continue

                        frame = data.reshape(-1)
                        rms = float(np.sqrt(np.mean(np.square(frame))))
                        # Smooth normalized level for UI sphere
                        level = min(1.0, rms * 8.0)
                        self.on_voice_level(level)

                        utterance = self.vad.process_frame(frame)
                        if utterance is not None:
                            try:
                                if self.verifier.is_enrolled:
                                    res = self.verifier.verify(utterance)
                                    if res.accepted:
                                        self.on_verified_segment(res, utterance)
                                    else:
                                        self.on_discarded_segment(res)
                            finally:
                                # Immediately wipe raw audio from memory
                                utterance[:] = 0.0
                                del utterance
            except Exception:
                if not mic_gap_open:
                    self.on_gap_open("no_microphone")
                    mic_gap_open = True
                self.on_voice_level(0.0)
                time.sleep(1.5)
