"""Local on-device transcription using mlx-whisper (Apple Silicon Metal)."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Literal, Optional

import mlx_whisper
import numpy as np
from pydantic import BaseModel, Field

LanguageMode = Literal["en", "hi", "mixed", "auto"]
LanguageMix = Literal["en", "hi", "mixed"]

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_RE = re.compile(r"[A-Za-z]")


class TranscriptionResult(BaseModel):
    text: str
    language_mix: LanguageMix
    detected_language: str
    confidence: float = Field(ge=0.0, le=1.0)
    word_count: int = Field(ge=0)


def classify_language_mix(text: str, detected_language: str) -> LanguageMix:
    """Classify transcript into en, hi, or mixed based on script characters and Whisper tag."""
    dev_count = len(_DEVANAGARI_RE.findall(text))
    lat_count = len(_LATIN_RE.findall(text))
    total = dev_count + lat_count

    if total == 0:
        if detected_language == "hi":
            return "hi"
        return "en"

    dev_ratio = dev_count / total
    lat_ratio = lat_count / total
    if dev_ratio >= 0.15 and lat_ratio >= 0.15:
        return "mixed"
    if dev_ratio > lat_ratio or detected_language == "hi":
        return "hi"
    return "en"


class LocalTranscriber:
    """Wraps mlx_whisper.transcribe on in-memory 16 kHz float32 audio."""

    def __init__(self, model_dir: Path, language_mode: LanguageMode = "en") -> None:
        self.model_dir = model_dir
        self.language_mode: LanguageMode = language_mode

    def transcribe(self, audio_16k: np.ndarray, language_mode: Optional[LanguageMode] = None) -> TranscriptionResult:
        mode = language_mode or self.language_mode
        if audio_16k.ndim != 1:
            audio_16k = audio_16k.reshape(-1)
        audio = audio_16k.astype(np.float32, copy=False)

        lang_arg: Optional[str]
        if mode == "en":
            lang_arg = "en"
        elif mode == "hi":
            lang_arg = "hi"
        else:
            lang_arg = None

        result = mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=str(self.model_dir),
            language=lang_arg,
            fp16=True,
            verbose=False,
        )

        text = str(result.get("text", "")).strip()
        detected_lang = str(result.get("language", lang_arg or "en"))
        segments = result.get("segments", []) or []

        confidences: list[float] = []
        for seg in segments:
            avg_logprob = float(seg.get("avg_logprob", -1.0))
            no_speech_prob = float(seg.get("no_speech_prob", 0.0))
            seg_conf = math.exp(max(-5.0, min(0.0, avg_logprob))) * max(0.0, 1.0 - no_speech_prob)
            confidences.append(max(0.0, min(1.0, seg_conf)))

        confidence = float(sum(confidences) / len(confidences)) if confidences else 0.0
        words = [w for w in text.split() if w.strip()]
        mix = classify_language_mix(text, detected_lang)

        return TranscriptionResult(
            text=text,
            language_mix=mix,
            detected_language=detected_lang,
            confidence=round(confidence, 4),
            word_count=len(words),
        )
