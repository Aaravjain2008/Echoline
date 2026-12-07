"""Stage 2 tests: Silero VAD, SpeechBrain speaker verification, and measured filter error rate."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from app.audio_pipeline import (
    FRAME_SAMPLES,
    SAMPLE_RATE,
    SileroVADSegmenter,
    SpeakerVerifier,
    VADConfig,
)

MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "spkrec-ecapa-voxceleb"


def _synthesize_speech(voice: str, text: str, out_wav: Path) -> np.ndarray:
    aiff_path = out_wav.with_suffix(".aiff")
    subprocess.run(["say", "-v", voice, "-o", str(aiff_path), text], check=True)
    subprocess.run(
        ["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff_path), str(out_wav)],
        check=True,
    )
    aiff_path.unlink(missing_ok=True)
    audio, sr = sf.read(out_wav, dtype="float32")
    assert sr == SAMPLE_RATE
    return audio


def _available_voices() -> list[str]:
    out = subprocess.check_output(["say", "-v", "?"], text=True)
    installed = {line.split()[0] for line in out.splitlines() if line.strip()}
    preferred = ["Samantha", "Daniel", "Karen", "Rishi", "Moira", "Tessa"]
    return [v for v in preferred if v in installed]


def test_silero_vad_ignores_silence_and_detects_speech(tmp_path: Path) -> None:
    vad = SileroVADSegmenter(VADConfig(threshold=0.5, min_speech_seconds=0.5, hangover_seconds=0.3))

    # 2 seconds of silence -> 0 segments
    silence = np.zeros(SAMPLE_RATE * 2, dtype=np.float32)
    segments = []
    for i in range(0, len(silence) - FRAME_SAMPLES + 1, FRAME_SAMPLES):
        seg = vad.process_frame(silence[i : i + FRAME_SAMPLES])
        if seg is not None:
            segments.append(seg)
    assert len(segments) == 0

    # Real synthesized speech -> >= 1 segment
    voices = _available_voices()
    assert voices, "No macOS say voices available"
    wav_path = tmp_path / "vad_test.wav"
    speech = _synthesize_speech(voices[0], "Testing local voice activity detection on Apple Silicon.", wav_path)
    vad.reset()
    for i in range(0, len(speech) - FRAME_SAMPLES + 1, FRAME_SAMPLES):
        seg = vad.process_frame(speech[i : i + FRAME_SAMPLES])
        if seg is not None:
            segments.append(seg)
    tail = vad.flush_pending()
    if tail is not None:
        segments.append(tail)
    assert len(segments) >= 1


def test_speaker_filter_enrolment_and_error_rate(tmp_path: Path) -> None:
    voices = _available_voices()
    assert len(voices) >= 3, f"Need at least 3 distinct voices to measure error rate, found {voices}"

    verifier = SpeakerVerifier(MODEL_DIR, similarity_threshold=0.50)

    enrol_texts = [
        "I am enrolling my voice so this local prototype only keeps my own speech.",
        "Every other speaker should be discarded without storing text or features.",
    ]
    same_speaker_texts = [
        "Today I am speaking at a steady pace while testing the local monitor.",
        "This afternoon was quiet and I took a short walk outside.",
        "The baseline requires ten days with at least five minutes of usable speech.",
    ]
    other_speaker_texts = [
        "Another person is talking nearby in the same room right now.",
        "Please disregard this voice because it does not belong to the enrolled user.",
    ]

    # Synthesize enrolment clips for voices[0]
    enrol_clips = [
        _synthesize_speech(voices[0], txt, tmp_path / f"enrol_{idx}.wav")
        for idx, txt in enumerate(enrol_texts)
    ]
    voiced_s = verifier.enroll(enrol_clips)
    assert voiced_s >= 3.0
    assert verifier.is_enrolled

    # Measure False Reject Rate (FRR) on same speaker
    false_rejects = 0
    total_same = 0
    for idx, txt in enumerate(same_speaker_texts):
        clip = _synthesize_speech(voices[0], txt, tmp_path / f"same_{idx}.wav")
        res = verifier.verify(clip)
        total_same += 1
        if not res.accepted:
            false_rejects += 1

    # Measure False Accept Rate (FAR) on other speakers
    false_accepts = 0
    total_other = 0
    for v in voices[1:]:
        for idx, txt in enumerate(other_speaker_texts):
            clip = _synthesize_speech(v, txt, tmp_path / f"other_{v}_{idx}.wav")
            res = verifier.verify(clip)
            total_other += 1
            if res.accepted:
                false_accepts += 1

    frr = false_rejects / total_same
    far = false_accepts / total_other
    eer_approx = (frr + far) / 2.0

    print(
        f"\n[Stage 2 Speaker Filter Benchmark] "
        f"Voices={voices} | Same={total_same} (FRR={frr:.3f}) | Other={total_other} (FAR={far:.3f}) | AvgError={eer_approx:.3f}"
    )

    # Clean up temporary WAVs
    for p in tmp_path.glob("*.wav"):
        p.unlink(missing_ok=True)

    assert frr <= 0.15, f"FRR too high: {frr:.3f}"
    assert far <= 0.15, f"FAR too high: {far:.3f}"
