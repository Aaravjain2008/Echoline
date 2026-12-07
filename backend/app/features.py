"""Stage 3 acoustic feature extraction using Parselmouth (Praat), NumPy, and SciPy.

Flagged features ONLY:
  - speaking_pace_wpm (and language-independent syllable_nuclei_per_sec)
  - pause_frequency_per_min, mean_pause_length_s, median_pause_length_s
  - pitch_variation_st (semitone std over voiced frames)

Quality context (recorded, never flagged on):
  - loudness_dbfs, noise_floor_dbfs, snr_db, audio_quality
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import parselmouth
from pydantic import BaseModel, Field
from scipy.signal import find_peaks

SAMPLE_RATE = 16000


class AcousticFeatures(BaseModel):
    duration_seconds: float = Field(ge=0.0)
    # Flagged features
    speaking_pace_wpm: float = Field(ge=0.0)
    syllable_nuclei_per_sec: float = Field(ge=0.0)
    pause_count: int = Field(ge=0)
    pause_frequency_per_min: float = Field(ge=0.0)
    mean_pause_length_s: float = Field(ge=0.0)
    median_pause_length_s: float = Field(ge=0.0)
    pitch_variation_st: float = Field(ge=0.0)
    pitch_median_hz: float = Field(ge=0.0)
    pitch_std_hz: float = Field(ge=0.0)
    voiced_fraction: float = Field(ge=0.0, le=1.0)
    # Quality context (not flagged)
    loudness_dbfs: float
    noise_floor_dbfs: float
    snr_db: float
    audio_quality: Literal["good", "fair", "noisy"]


def _frame_rms_dbfs(audio: np.ndarray, frame_ms: int = 25, hop_ms: int = 10) -> np.ndarray:
    frame_len = int(SAMPLE_RATE * frame_ms / 1000)
    hop_len = int(SAMPLE_RATE * hop_ms / 1000)
    if len(audio) < frame_len:
        rms = float(np.sqrt(np.mean(np.square(audio)) + 1e-12))
        return np.array([20.0 * np.log10(rms + 1e-9)], dtype=np.float32)

    starts = range(0, len(audio) - frame_len + 1, hop_len)
    rms_vals = [
        float(np.sqrt(np.mean(np.square(audio[s : s + frame_len])) + 1e-12))
        for s in starts
    ]
    arr = np.asarray(rms_vals, dtype=np.float32)
    return 20.0 * np.log10(arr + 1e-9)


def _detect_internal_pauses(
    frame_db: np.ndarray,
    hop_s: float = 0.010,
    min_pause_seconds: float = 0.25,
    silence_margin_db: float = 12.0,
) -> list[float]:
    """Detect internal silence pauses (ignoring leading and trailing silence)."""
    if len(frame_db) < 10:
        return []

    speech_ref_db = float(np.percentile(frame_db, 85))
    noise_ref_db = float(np.percentile(frame_db, 10))
    # Threshold sits below active speech and slightly above noise floor
    thresh_db = max(noise_ref_db + 4.0, speech_ref_db - silence_margin_db)
    is_silent = frame_db < thresh_db

    # Trim leading and trailing silence so we only measure internal pauses
    speech_indices = np.where(~is_silent)[0]
    if len(speech_indices) < 2:
        return []
    first_speech = int(speech_indices[0])
    last_speech = int(speech_indices[-1])
    internal = is_silent[first_speech : last_speech + 1]

    pauses: list[float] = []
    run = 0
    for val in internal:
        if val:
            run += 1
        else:
            if run * hop_s >= min_pause_seconds:
                pauses.append(run * hop_s)
            run = 0
    return pauses


def _estimate_syllable_nuclei_rate(audio: np.ndarray, duration_s: float) -> float:
    """Language-independent syllable-nuclei rate from smoothed amplitude envelope."""
    if duration_s <= 0.1 or len(audio) < 320:
        return 0.0
    hop_len = int(SAMPLE_RATE * 0.010)
    frame_len = int(SAMPLE_RATE * 0.030)
    if len(audio) < frame_len:
        return 0.0
    env = np.array(
        [
            float(np.sqrt(np.mean(np.square(audio[s : s + frame_len])) + 1e-12))
            for s in range(0, len(audio) - frame_len + 1, hop_len)
        ],
        dtype=np.float32,
    )
    if np.max(env) <= 1e-5:
        return 0.0
    # Smooth over 50ms
    kernel = np.ones(5, dtype=np.float32) / 5.0
    smooth = np.convolve(env, kernel, mode="same")
    prominence = max(1e-4, float(np.percentile(smooth, 75)) * 0.20)
    # Minimum 110ms between syllable nuclei (~9 syllables/sec max)
    peaks, _ = find_peaks(smooth, distance=11, prominence=prominence)
    return float(len(peaks) / duration_s)


def extract_acoustic_features(
    audio_16k: np.ndarray,
    word_count: int,
    min_pause_seconds: float = 0.25,
) -> AcousticFeatures:
    """Extract Stage 3 acoustic & timing features from in-memory 16 kHz mono float32 audio."""
    if audio_16k.ndim != 1:
        audio_16k = audio_16k.reshape(-1)
    audio = audio_16k.astype(np.float32, copy=False)
    duration_s = max(0.001, len(audio) / float(SAMPLE_RATE))

    # Loudness & background noise context
    rms_total = float(np.sqrt(np.mean(np.square(audio)) + 1e-12))
    loudness_dbfs = float(20.0 * np.log10(rms_total + 1e-9))
    frame_db = _frame_rms_dbfs(audio)
    noise_floor_dbfs = float(np.percentile(frame_db, 10))
    snr_db = max(0.0, loudness_dbfs - noise_floor_dbfs)

    if snr_db >= 15.0:
        quality: Literal["good", "fair", "noisy"] = "good"
    elif snr_db >= 8.0:
        quality = "fair"
    else:
        quality = "noisy"

    # Pauses
    pauses = _detect_internal_pauses(frame_db, min_pause_seconds=min_pause_seconds)
    pause_count = len(pauses)
    pause_freq_per_min = pause_count / (duration_s / 60.0)
    mean_pause = float(np.mean(pauses)) if pauses else 0.0
    median_pause = float(np.median(pauses)) if pauses else 0.0

    # Speaking pace
    speaking_pace_wpm = (word_count / duration_s) * 60.0
    syllable_rate = _estimate_syllable_nuclei_rate(audio, duration_s)

    # Pitch variation via Praat (Parselmouth)
    sound = parselmouth.Sound(audio.astype(np.float64), sampling_frequency=float(SAMPLE_RATE))
    pitch = sound.to_pitch(time_step=0.01, pitch_floor=75.0, pitch_ceiling=500.0)
    f0 = pitch.selected_array["frequency"]
    voiced_f0 = f0[f0 > 0.0]
    voiced_fraction = float(len(voiced_f0) / max(1, len(f0)))

    if len(voiced_f0) >= 3:
        pitch_median_hz = float(np.median(voiced_f0))
        pitch_std_hz = float(np.std(voiced_f0))
        semitones = 12.0 * np.log2(voiced_f0 / pitch_median_hz)
        pitch_variation_st = float(np.std(semitones))
    else:
        pitch_median_hz = 0.0
        pitch_std_hz = 0.0
        pitch_variation_st = 0.0

    return AcousticFeatures(
        duration_seconds=round(duration_s, 3),
        speaking_pace_wpm=round(speaking_pace_wpm, 2),
        syllable_nuclei_per_sec=round(syllable_rate, 3),
        pause_count=pause_count,
        pause_frequency_per_min=round(pause_freq_per_min, 2),
        mean_pause_length_s=round(mean_pause, 3),
        median_pause_length_s=round(median_pause, 3),
        pitch_variation_st=round(pitch_variation_st, 3),
        pitch_median_hz=round(pitch_median_hz, 2),
        pitch_std_hz=round(pitch_std_hz, 2),
        voiced_fraction=round(voiced_fraction, 3),
        loudness_dbfs=round(loudness_dbfs, 2),
        noise_floor_dbfs=round(noise_floor_dbfs, 2),
        snr_db=round(snr_db, 2),
        audio_quality=quality,
    )
