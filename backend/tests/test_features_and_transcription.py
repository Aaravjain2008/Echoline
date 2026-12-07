"""Stage 3 tests: local mlx-whisper transcription and Parselmouth/SciPy acoustic features on known-answer recordings."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from app.features import SAMPLE_RATE, extract_acoustic_features
from app.transcriber import LocalTranscriber, classify_language_mix

WHISPER_DIR = Path(__file__).resolve().parent.parent / "models" / "whisper-small-mlx"


def _synth(voice: str, text: str, out_wav: Path, rate: int | None = None) -> np.ndarray:
    aiff_path = out_wav.with_suffix(".aiff")
    cmd = ["say", "-v", voice]
    if rate is not None:
        cmd.extend(["-r", str(rate)])
    cmd.extend(["-o", str(aiff_path), text])
    subprocess.run(cmd, check=True)
    subprocess.run(
        ["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff_path), str(out_wav)],
        check=True,
    )
    aiff_path.unlink(missing_ok=True)
    audio, sr = sf.read(out_wav, dtype="float32")
    assert sr == SAMPLE_RATE
    return audio


def test_pitch_variation_known_answers() -> None:
    duration_s = 2.0
    t = np.linspace(0.0, duration_s, int(SAMPLE_RATE * duration_s), endpoint=False, dtype=np.float64)

    # Flat 150 Hz tone
    flat = (0.2 * np.sin(2.0 * np.pi * 150.0 * t)).astype(np.float32)
    flat_feats = extract_acoustic_features(flat, word_count=0)
    assert 145.0 <= flat_feats.pitch_median_hz <= 155.0
    assert flat_feats.pitch_variation_st < 0.25

    # Modulated 120..180 Hz tone (FM)
    inst_freq = 150.0 + 30.0 * np.sin(2.0 * np.pi * 1.5 * t)
    phase = 2.0 * np.pi * np.cumsum(inst_freq) / SAMPLE_RATE
    varied = (0.2 * np.sin(phase)).astype(np.float32)
    varied_feats = extract_acoustic_features(varied, word_count=0)
    assert varied_feats.pitch_variation_st > 1.5
    assert varied_feats.pitch_variation_st > flat_feats.pitch_variation_st * 5.0


def _trim_silence(audio: np.ndarray, thresh: float = 0.01) -> np.ndarray:
    idx = np.where(np.abs(audio) > thresh)[0]
    if len(idx) == 0:
        return audio
    return audio[idx[0] : idx[-1] + 1]


def test_pause_count_and_length_known_answers(tmp_path: Path) -> None:
    p1 = _trim_silence(_synth("Samantha", "First phrase", tmp_path / "p1.wav"))
    p2 = _trim_silence(_synth("Samantha", "Second phrase", tmp_path / "p2.wav"))
    p3 = _trim_silence(_synth("Samantha", "Third phrase", tmp_path / "p3.wav"))

    gap1 = np.zeros(int(0.80 * SAMPLE_RATE), dtype=np.float32)
    gap2 = np.zeros(int(1.20 * SAMPLE_RATE), dtype=np.float32)
    combined = np.concatenate([p1, gap1, p2, gap2, p3])

    feats = extract_acoustic_features(combined, word_count=6, min_pause_seconds=0.25)
    assert feats.pause_count == 2
    # Known mean pause length is (0.80 + 1.20) / 2 = 1.00 s (+ quiet consonant decay)
    assert 0.90 <= feats.mean_pause_length_s <= 1.25
    assert feats.pause_frequency_per_min > 0.0

    for p in tmp_path.glob("*.wav"):
        p.unlink(missing_ok=True)


def test_speaking_pace_fast_vs_slow(tmp_path: Path) -> None:
    sentence = "The quick brown fox jumps over the lazy dog near the quiet river."
    slow_audio = _synth("Samantha", sentence, tmp_path / "slow.wav", rate=110)
    fast_audio = _synth("Samantha", sentence, tmp_path / "fast.wav", rate=220)

    transcriber = LocalTranscriber(WHISPER_DIR, language_mode="en")
    slow_tr = transcriber.transcribe(slow_audio)
    fast_tr = transcriber.transcribe(fast_audio)

    slow_feats = extract_acoustic_features(slow_audio, word_count=slow_tr.word_count)
    fast_feats = extract_acoustic_features(fast_audio, word_count=fast_tr.word_count)

    assert fast_feats.speaking_pace_wpm > slow_feats.speaking_pace_wpm * 1.25
    assert fast_feats.syllable_nuclei_per_sec > slow_feats.syllable_nuclei_per_sec * 1.25

    for p in tmp_path.glob("*.wav"):
        p.unlink(missing_ok=True)


def test_transcription_and_quality_context(tmp_path: Path) -> None:
    expected_words = {"testing", "local", "speech", "transcription", "apple", "silicon"}
    clean_audio = _synth(
        "Samantha",
        "Testing local speech transcription on Apple Silicon.",
        tmp_path / "transcribe.wav",
    )

    transcriber = LocalTranscriber(WHISPER_DIR, language_mode="en")
    tr = transcriber.transcribe(clean_audio)
    got_words = {w.strip(".,!?").lower() for w in tr.text.split()}
    overlap = len(expected_words & got_words) / len(expected_words)

    assert overlap >= 0.80, f"Transcript mismatch: {tr.text!r}"
    assert tr.language_mix == "en"
    assert tr.confidence > 0.50

    clean_feats = extract_acoustic_features(clean_audio, word_count=tr.word_count)
    rng = np.random.default_rng(42)
    noisy_audio = clean_audio + rng.normal(0.0, 0.05, size=clean_audio.shape).astype(np.float32)
    noisy_feats = extract_acoustic_features(noisy_audio, word_count=tr.word_count)

    assert clean_feats.snr_db > noisy_feats.snr_db + 8.0
    assert clean_feats.audio_quality == "good"

    for p in tmp_path.glob("*.wav"):
        p.unlink(missing_ok=True)


def test_language_mix_classification() -> None:
    assert classify_language_mix("Hello, I am speaking in English today.", "en") == "en"
    assert classify_language_mix("नमस्ते, आज मौसम बहुत अच्छा है।", "hi") == "hi"
    assert classify_language_mix("आज meeting बहुत late हो गई", "hi") == "mixed"
