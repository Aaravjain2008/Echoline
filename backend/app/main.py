"""Local-first FastAPI service bound strictly to 127.0.0.1 with bearer token auth and SQLCipher storage."""

from __future__ import annotations

import os
import secrets
import shutil
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

import numpy as np
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.audio_pipeline import (
    AudioCaptureManager,
    GapEvent,
    HeartbeatGapTracker,
    SileroVADSegmenter,
    SpeakerVerifier,
    VerificationResult,
)
from app.database import EncryptedDatabase, StoredUtterance
from app.features import AcousticFeatures, extract_acoustic_features
from app.hallucination_guard import ExplanationResult
from app.llm_explainer import explain_report_with_hermes
from app.pdf_report import render_weekly_report_pdf
from app.statistics_engine import (
    BaselineConfig,
    BaselineSummary,
    DailyFeatureSummary,
    WeeklyReport,
    compute_daily_summaries,
    evaluate_learning_and_baseline,
    generate_weekly_report,
)
from app.transcriber import LanguageMode, LocalTranscriber


class ListeningState(str, Enum):
    LISTENING = "listening"
    PAUSED = "paused"


class Phase(str, Enum):
    LEARNING = "learning"
    MONITORING = "monitoring"


class ServiceStatus(BaseModel):
    listening_state: ListeningState
    phase: Phase
    learning_day: int = Field(ge=1)
    learning_total_days: int = Field(default=14, ge=1)
    usable_speech_seconds_today: float = Field(default=0.0, ge=0.0)
    voice_level: float = Field(default=0.0, ge=0.0, le=1.0)
    gap_count: int = Field(default=0, ge=0)
    consent_given: bool = False
    enrolled: bool = False
    enrolment_seconds: float = 0.0
    mic_available: bool = True
    accepted_segments: int = 0
    discarded_segments: int = 0
    last_decision: Optional[str] = None
    language_mode: LanguageMode = "en"
    latest_utterance: Optional[StoredUtterance] = None
    stored_utterance_count: int = 0
    is_demo: bool = False
    stage: int = 7


class DailyQualityRow(BaseModel):
    day_date: str
    usable_minutes: float
    utterance_count: int
    mean_confidence: float
    mean_noise_floor_dbfs: float
    mean_snr_db: float
    audio_quality: str
    gap_count: int
    gap_reasons: list[str]


class DailyQualityResponse(BaseModel):
    accepted_segments: int
    discarded_segments: int
    days: list[DailyQualityRow]


class ReportFeedbackRequest(BaseModel):
    status: str = Field(pattern="^(ok|wrong|unclear)$")
    matched_experience: str = Field(pattern="^(matched|did_not_match|unsure)$")
    note: str = Field(default="", max_length=500)


class LocalHealthResponse(BaseModel):
    healthy: bool
    listening_unexpectedly_stopped: bool
    free_disk_gb: float
    low_storage_warning: bool
    ollama_reachable: bool
    deepseek_64k_ready: bool
    hermes_installed: bool
    warnings: list[str]


class EnrolmentResponse(BaseModel):
    enrolled: bool
    enrolment_seconds: float
    message: str


class LanguageConfigRequest(BaseModel):
    language_mode: LanguageMode


class UserNoteRequest(BaseModel):
    day_date: str
    tag: str = Field(pattern="^(illness|poor_sleep|new_microphone|other)$")
    note_text: str = Field(min_length=1, max_length=1000)


class FlagFeedbackRequest(BaseModel):
    marked_wrong: bool
    reason: str = Field(default="", max_length=500)


class PatternsResponse(BaseModel):
    language_mix: str
    phase: Phase
    learning_day: int
    learning_total_days: int
    learning_reason: Optional[str] = None
    is_demo: bool = False
    baseline: Optional[BaselineSummary] = None
    daily_summaries: list[DailyFeatureSummary] = Field(default_factory=list)


class ServiceState:
    """Service state backed by SQLCipher EncryptedDatabase + Stage 5 statistics."""

    def __init__(
        self,
        token: Optional[str] = None,
        db_key: Optional[str] = None,
        model_dir: Optional[Path] = None,
        whisper_dir: Optional[Path] = None,
        state_dir: Optional[Path] = None,
        enable_audio_capture: bool = False,
        enable_scheduler: bool = True,
    ) -> None:
        self.token: str = token or os.environ.get("VPM_API_TOKEN") or secrets.token_urlsafe(32)
        self.listening_state: ListeningState = ListeningState.LISTENING
        self.phase: Phase = Phase.LEARNING
        self.learning_day: int = 1
        self.learning_total_days: int = 14
        self.usable_speech_seconds_today: float = 0.0
        self.voice_level: float = 0.0
        self.consent_given: bool = False
        self.enrolment_seconds: float = 0.0
        self.mic_available: bool = True
        self.accepted_segments: int = 0
        self.discarded_segments: int = 0
        self.last_decision: Optional[str] = None
        self.is_demo: bool = False
        self._open_gap_ids: dict[str, int] = {}

        base_dir = Path(__file__).resolve().parent.parent
        self.model_dir = model_dir or (base_dir / "models" / "spkrec-ecapa-voxceleb")
        self.whisper_dir = whisper_dir or (base_dir / "models" / "whisper-small-mlx")
        self.state_dir = state_dir or Path(os.environ.get("VPM_STATE_DIR", str(base_dir / ".state")))
        self.enable_audio_capture = enable_audio_capture
        self.enable_scheduler = enable_scheduler

        resolved_key = db_key or os.environ.get("VPM_DB_KEY") or secrets.token_hex(32)
        self.db_key = resolved_key
        self.backend_dir = base_dir
        self.db = EncryptedDatabase(self.state_dir / "voice_monitor.db", resolved_key)
        self.heartbeat = HeartbeatGapTracker(self.state_dir)
        self.verifier = SpeakerVerifier(self.model_dir, similarity_threshold=0.50)
        self.transcriber = LocalTranscriber(self.whisper_dir, language_mode="en")
        self.baseline_config = BaselineConfig()
        self.audio_manager: Optional[AudioCaptureManager] = None
        self.scheduler: Optional[BackgroundScheduler] = None

        self._restore_from_db()

    def _restore_from_db(self) -> None:
        self.consent_given = self.db.get_setting("consent_given") == "1"
        self.is_demo = self.db.get_setting("is_demo") == "1"
        lang = self.db.get_setting("language_mode", "en")
        if lang in ("en", "hi", "mixed", "auto"):
            self.transcriber.language_mode = lang  # type: ignore[assignment]
        enrolled = self.db.load_enrolment()
        if enrolled is not None:
            vec, secs = enrolled
            self.verifier._enrolled_embedding = vec
            self.enrolment_seconds = secs
        self._refresh_phase_from_db()

    def _refresh_phase_from_db(self) -> None:
        mix = "en" if self.transcriber.language_mode == "auto" else self.transcriber.language_mode
        utterances = self.db.list_utterances(limit=100000)
        daily = compute_daily_summaries(utterances, language_mix=mix)
        existing = self._load_baseline_model(mix)
        phase_str, baseline, _, day_num = evaluate_learning_and_baseline(
            daily, language_mix=mix, config=self.baseline_config, existing_baseline=existing
        )
        self.phase = Phase(phase_str)
        self.learning_day = max(1, day_num)
        if baseline is not None and existing is None:
            self.db.save_baseline(mix, baseline.qualifying_days, baseline.model_dump())

    def _load_baseline_model(self, language_mix: str) -> Optional[BaselineSummary]:
        raw = self.db.load_baseline(language_mix)
        if not raw:
            return None
        return BaselineSummary.model_validate(raw)

    def startup(self) -> None:
        crash_gap = self.heartbeat.startup_check()
        if crash_gap is not None:
            self.db.insert_gap(crash_gap.reason, crash_gap.started_at, crash_gap.ended_at)

        if self.enable_audio_capture:
            vad = SileroVADSegmenter()
            self.audio_manager = AudioCaptureManager(
                verifier=self.verifier,
                vad=vad,
                on_gap_open=self.open_gap,
                on_gap_close=self.close_gap,
                on_verified_segment=self._on_verified,
                on_discarded_segment=self._on_discarded,
                on_voice_level=self._on_voice_level,
            )
            self.audio_manager.start()

        if self.enable_scheduler:
            self.scheduler = BackgroundScheduler(daemon=True)
            self.scheduler.add_job(self._scheduled_report_check, "interval", hours=24, id="weekly_check")
            self.scheduler.start()

    def shutdown(self) -> None:
        if self.scheduler is not None and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        if self.audio_manager is not None:
            self.audio_manager.stop()
        self.heartbeat.write_heartbeat(clean_shutdown=True)
        self.db.close()

    def _scheduled_report_check(self) -> None:
        mix = "en" if self.transcriber.language_mode == "auto" else self.transcriber.language_mode
        self.generate_and_save_report(language_mix=mix)

    def open_gap(self, reason: str) -> None:
        if reason in self._open_gap_ids:
            return
        if reason == "no_microphone":
            self.mic_available = False
        gap_id = self.db.insert_gap(reason, datetime.now(timezone.utc), None)
        self._open_gap_ids[reason] = gap_id

    def close_gap(self, reason: str) -> None:
        if reason == "no_microphone":
            self.mic_available = True
        gap_id = self._open_gap_ids.pop(reason, None)
        if gap_id is not None:
            self.db.close_gap(gap_id, datetime.now(timezone.utc))

    def _on_verified(self, result: VerificationResult, audio_16k: np.ndarray) -> None:
        self.accepted_segments += 1
        self.usable_speech_seconds_today += result.duration_seconds
        self.last_decision = f"accepted ({result.similarity:.2f})"

        tr = self.transcriber.transcribe(audio_16k)
        feats = extract_acoustic_features(audio_16k, word_count=tr.word_count)
        self.db.insert_utterance(
            timestamp=datetime.now(timezone.utc),
            language_mix=tr.language_mix,
            detected_language=tr.detected_language,
            transcript_confidence=tr.confidence,
            transcript_text=tr.text,
            features=feats,
        )
        self._refresh_phase_from_db()

    def _on_discarded(self, result: VerificationResult) -> None:
        self.discarded_segments += 1
        self.last_decision = f"discarded ({result.similarity:.2f})"

    def _on_voice_level(self, level: float) -> None:
        self.voice_level = max(0.0, min(1.0, level))

    def pause(self) -> ServiceStatus:
        if self.listening_state != ListeningState.PAUSED:
            self.listening_state = ListeningState.PAUSED
            self.voice_level = 0.0
            self.open_gap("user_pause")
            if self.audio_manager is not None:
                self.audio_manager.set_paused(True)
        return self.to_status()

    def resume(self) -> ServiceStatus:
        if self.listening_state != ListeningState.LISTENING:
            self.listening_state = ListeningState.LISTENING
            self.close_gap("user_pause")
            if self.audio_manager is not None:
                self.audio_manager.set_paused(False)
        return self.to_status()

    def delete_everything(self) -> ServiceStatus:
        self.db.delete_everything()
        self.verifier.clear_enrolment()
        self.consent_given = False
        self.is_demo = False
        self.phase = Phase.LEARNING
        self.learning_day = 1
        self.enrolment_seconds = 0.0
        self.usable_speech_seconds_today = 0.0
        self.accepted_segments = 0
        self.discarded_segments = 0
        self.last_decision = None
        self._open_gap_ids.clear()
        return self.to_status()

    def get_patterns(self, language_mix: str = "en") -> PatternsResponse:
        utterances = self.db.list_utterances(limit=100000)
        daily = compute_daily_summaries(utterances, language_mix=language_mix)
        existing = self._load_baseline_model(language_mix)
        phase_str, baseline, reason, day_num = evaluate_learning_and_baseline(
            daily, language_mix=language_mix, config=self.baseline_config, existing_baseline=existing
        )
        return PatternsResponse(
            language_mix=language_mix,
            phase=Phase(phase_str),
            learning_day=max(1, day_num),
            learning_total_days=self.learning_total_days,
            learning_reason=reason,
            is_demo=self.is_demo,
            baseline=baseline,
            daily_summaries=daily,
        )

    def generate_and_save_report(
        self,
        language_mix: str = "en",
        week_end_date: Optional[str] = None,
    ) -> WeeklyReport:
        utterances = self.db.list_utterances(limit=100000)
        gaps = self.db.list_gaps()
        notes = self.db.list_user_notes()
        feedback = self.db.get_flag_feedback()
        existing_base = self._load_baseline_model(language_mix)
        prior_reports = [WeeklyReport.model_validate(r) for r in self.db.list_weekly_reports()]
        prior = next((r for r in prior_reports if r.language_mix == language_mix), None)

        report, new_baseline = generate_weekly_report(
            utterances=utterances,
            gaps=gaps,
            user_notes=notes,
            flag_feedback=feedback,
            language_mix=language_mix,
            config=self.baseline_config,
            existing_baseline=existing_base,
            previous_report=prior,
            week_end_date=week_end_date,
            is_demo=self.is_demo,
        )
        if new_baseline is not None and existing_base is None:
            self.db.save_baseline(language_mix, new_baseline.qualifying_days, new_baseline.model_dump())
            self.phase = Phase.MONITORING

        self.db.save_weekly_report(report.report_id, report.week_start, language_mix, report.model_dump())
        return report

    def simulate_demo_weeks(self) -> list[WeeklyReport]:
        """Populate a clearly labelled 21-day synthetic demo dataset (14 learning + 7 monitoring)."""
        self.db.delete_everything()
        self.consent_given = True
        self.db.set_setting("consent_given", "1")
        self.is_demo = True
        self.db.set_setting("is_demo", "1")
        self.db.set_setting("language_mode", "en")

        rng = np.random.default_rng(2026)
        start_day = datetime.now(timezone.utc).date() - timedelta(days=20)

        for day_idx in range(21):
            day_dt = start_day + timedelta(days=day_idx)
            is_planted_change = day_idx >= 16  # 5 days in week 3 have slower pace + longer pauses
            for seg in range(6):
                ts = datetime(day_dt.year, day_dt.month, day_dt.day, 10 + seg, 0, tzinfo=timezone.utc)
                pace = float(rng.normal(112.0 if is_planted_change else 148.0, 4.0))
                pause_freq = float(rng.normal(11.5 if is_planted_change else 6.0, 0.8))
                pause_len = float(rng.normal(1.15 if is_planted_change else 0.55, 0.06))
                pitch_var = float(rng.normal(2.5, 0.15))

                feats = AcousticFeatures(
                    duration_seconds=65.0,
                    speaking_pace_wpm=round(max(60.0, pace), 2),
                    syllable_nuclei_per_sec=round(max(1.5, pace / 42.0), 3),
                    pause_count=int(round(pause_freq)),
                    pause_frequency_per_min=round(max(0.5, pause_freq), 2),
                    mean_pause_length_s=round(max(0.25, pause_len), 3),
                    median_pause_length_s=round(max(0.25, pause_len), 3),
                    pitch_variation_st=round(max(0.5, pitch_var), 3),
                    pitch_median_hz=175.0,
                    pitch_std_hz=22.0,
                    voiced_fraction=0.65,
                    loudness_dbfs=-21.0,
                    noise_floor_dbfs=-45.0,
                    snr_db=24.0,
                    audio_quality="good",
                )
                self.db.insert_utterance(
                    timestamp=ts,
                    language_mix="en",
                    detected_language="en",
                    transcript_confidence=0.92,
                    transcript_text="[Demo synthetic speech segment]",
                    features=feats,
                )

        note_day = (start_day + timedelta(days=17)).isoformat()
        self.db.add_user_note(note_day, "poor_sleep", "Demo context note: slept poorly before this week.")

        w1 = self.generate_and_save_report("en", week_end_date=(start_day + timedelta(days=6)).isoformat())
        w2 = self.generate_and_save_report("en", week_end_date=(start_day + timedelta(days=13)).isoformat())
        w3 = self.generate_and_save_report("en", week_end_date=(start_day + timedelta(days=20)).isoformat())
        self._refresh_phase_from_db()
        return [w1, w2, w3]

    def to_status(self) -> ServiceStatus:
        utterances = self.db.list_utterances(limit=1000)
        gaps = self.db.list_gaps()
        return ServiceStatus(
            listening_state=self.listening_state,
            phase=self.phase,
            learning_day=self.learning_day,
            learning_total_days=self.learning_total_days,
            usable_speech_seconds_today=round(self.usable_speech_seconds_today, 2),
            voice_level=round(self.voice_level, 4),
            gap_count=len(gaps),
            consent_given=self.consent_given,
            enrolled=self.verifier.is_enrolled,
            enrolment_seconds=round(self.enrolment_seconds, 2),
            mic_available=self.mic_available,
            accepted_segments=self.accepted_segments,
            discarded_segments=self.discarded_segments,
            last_decision=self.last_decision,
            language_mode=self.transcriber.language_mode,
            latest_utterance=utterances[-1] if utterances else None,
            stored_utterance_count=len(utterances),
            is_demo=self.is_demo,
        )


def create_app(state: Optional[ServiceState] = None) -> FastAPI:
    app_state = state or ServiceState(
        enable_audio_capture=os.environ.get("VPM_ENABLE_AUDIO", "0") == "1"
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        app_state.startup()
        try:
            yield
        finally:
            app_state.shutdown()

    app = FastAPI(
        title="Voice Pattern Monitor Local Service",
        version="0.5.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.service = app_state

    def verify_token(authorization: Optional[str] = Header(default=None)) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing bearer token",
            )
        provided = authorization.removeprefix("Bearer ").strip()
        if not secrets.compare_digest(provided, app_state.token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid bearer token",
            )

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "stage": 7, "version": "0.7.0-selftest-frozen"}

    @app.get("/v1/status", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def get_status() -> ServiceStatus:
        return app_state.to_status()

    @app.post("/v1/control/pause", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def pause_listening() -> ServiceStatus:
        return app_state.pause()

    @app.post("/v1/control/resume", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def resume_listening() -> ServiceStatus:
        return app_state.resume()

    @app.post("/v1/consent", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def grant_consent() -> ServiceStatus:
        app_state.consent_given = True
        app_state.db.set_setting("consent_given", "1")
        return app_state.to_status()

    @app.post("/v1/config/language", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def set_language_mode(req: LanguageConfigRequest) -> ServiceStatus:
        app_state.transcriber.language_mode = req.language_mode
        app_state.db.set_setting("language_mode", req.language_mode)
        app_state._refresh_phase_from_db()
        return app_state.to_status()

    @app.post("/v1/enrolment/record", response_model=EnrolmentResponse, dependencies=[Depends(verify_token)])
    def record_enrolment(duration_seconds: float = 5.0) -> EnrolmentResponse:
        if not app_state.consent_given:
            raise HTTPException(status_code=400, detail="Explicit consent is required before enrolment.")
        manager = app_state.audio_manager or AudioCaptureManager(
            verifier=app_state.verifier,
            vad=SileroVADSegmenter(),
            on_gap_open=app_state.open_gap,
            on_gap_close=app_state.close_gap,
            on_verified_segment=app_state._on_verified,
            on_discarded_segment=app_state._on_discarded,
            on_voice_level=app_state._on_voice_level,
        )
        segments = manager.record_enrolment_clip(duration_seconds=min(max(duration_seconds, 3.0), 10.0))
        try:
            voiced_seconds = app_state.verifier.enroll(segments)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        app_state.enrolment_seconds = voiced_seconds
        if app_state.verifier._enrolled_embedding is not None:
            app_state.db.save_enrolment(app_state.verifier._enrolled_embedding, voiced_seconds)
        return EnrolmentResponse(
            enrolled=True,
            enrolment_seconds=round(voiced_seconds, 2),
            message=f"Enrolled with {voiced_seconds:.1f}s of clear speech.",
        )

    @app.post("/v1/enrolment/reset", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def reset_enrolment() -> ServiceStatus:
        app_state.verifier.clear_enrolment()
        app_state.db.clear_enrolment()
        app_state.enrolment_seconds = 0.0
        return app_state.to_status()

    @app.get("/v1/gaps", response_model=list[GapEvent], dependencies=[Depends(verify_token)])
    def list_gaps() -> list[GapEvent]:
        return app_state.db.list_gaps()

    @app.post("/v1/gaps/sleep", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def log_sleep() -> ServiceStatus:
        app_state.open_gap("sleep")
        app_state.voice_level = 0.0
        if app_state.audio_manager is not None:
            app_state.audio_manager.set_paused(True)
        return app_state.to_status()

    @app.post("/v1/gaps/wake", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def log_wake() -> ServiceStatus:
        app_state.close_gap("sleep")
        if app_state.audio_manager is not None and app_state.listening_state == ListeningState.LISTENING:
            app_state.audio_manager.set_paused(False)
        return app_state.to_status()

    @app.get("/v1/privacy/transcripts", response_model=list[StoredUtterance], dependencies=[Depends(verify_token)])
    def list_transcripts(limit: int = 100) -> list[StoredUtterance]:
        return app_state.db.list_utterances(limit=limit)

    @app.get("/v1/privacy/export", dependencies=[Depends(verify_token)])
    def export_transcripts() -> Response:
        return Response(content=app_state.db.export_all_json(), media_type="application/json")

    @app.delete("/v1/privacy/transcripts/{utterance_id}", dependencies=[Depends(verify_token)])
    def delete_transcript(utterance_id: int) -> dict[str, bool]:
        deleted = app_state.db.delete_utterance(utterance_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Transcript not found")
        return {"deleted": True}

    @app.delete("/v1/privacy/everything", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def delete_everything() -> ServiceStatus:
        return app_state.delete_everything()

    # --- Stage 5 endpoints ---

    @app.get("/v1/patterns", response_model=PatternsResponse, dependencies=[Depends(verify_token)])
    def get_patterns(language_mix: str = "en") -> PatternsResponse:
        return app_state.get_patterns(language_mix=language_mix)

    @app.get("/v1/reports/weekly", response_model=list[WeeklyReport], dependencies=[Depends(verify_token)])
    def list_weekly_reports() -> list[WeeklyReport]:
        return [WeeklyReport.model_validate(r) for r in app_state.db.list_weekly_reports()]

    @app.post("/v1/reports/weekly/generate", response_model=WeeklyReport, dependencies=[Depends(verify_token)])
    def generate_weekly(language_mix: str = "en") -> WeeklyReport:
        return app_state.generate_and_save_report(language_mix=language_mix)

    @app.get("/v1/reports/weekly/{report_id}/pdf", dependencies=[Depends(verify_token)])
    def export_weekly_pdf(report_id: str) -> Response:
        reports = [WeeklyReport.model_validate(r) for r in app_state.db.list_weekly_reports()]
        target = next((r for r in reports if r.report_id == report_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail="Weekly report not found")
        pdf_bytes = render_weekly_report_pdf(target)
        return Response(content=pdf_bytes, media_type="application/pdf")

    @app.post("/v1/reports/weekly/{report_id}/explain", response_model=ExplanationResult, dependencies=[Depends(verify_token)])
    def explain_weekly_report(report_id: str) -> ExplanationResult:
        reports = [WeeklyReport.model_validate(r) for r in app_state.db.list_weekly_reports()]
        target = next((r for r in reports if r.report_id == report_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail="Weekly report not found")
        return explain_report_with_hermes(
            report=target,
            db_path=app_state.db.db_path,
            db_key=app_state.db_key,
            state_dir=app_state.state_dir,
            backend_dir=app_state.backend_dir,
        )

    @app.get("/v1/notes", dependencies=[Depends(verify_token)])
    def list_notes() -> list[dict[str, object]]:
        return app_state.db.list_user_notes()

    @app.post("/v1/notes", dependencies=[Depends(verify_token)])
    def add_note(req: UserNoteRequest) -> dict[str, object]:
        note_id = app_state.db.add_user_note(req.day_date, req.tag, req.note_text)
        return {"id": note_id, "day_date": req.day_date, "tag": req.tag, "note_text": req.note_text}

    @app.post("/v1/flags/{finding_id}/feedback", dependencies=[Depends(verify_token)])
    def set_flag_feedback(finding_id: str, req: FlagFeedbackRequest) -> dict[str, object]:
        app_state.db.set_flag_feedback(finding_id, req.marked_wrong, req.reason)
        # Re-generate latest report so marked_wrong state is reflected
        mix = "en" if app_state.transcriber.language_mode == "auto" else app_state.transcriber.language_mode
        app_state.generate_and_save_report(language_mix=mix)
        return {"finding_id": finding_id, "marked_wrong": req.marked_wrong}

    @app.post("/v1/demo/simulate", response_model=list[WeeklyReport], dependencies=[Depends(verify_token)])
    def simulate_demo() -> list[WeeklyReport]:
        return app_state.simulate_demo_weeks()

    @app.post("/v1/demo/clear", response_model=ServiceStatus, dependencies=[Depends(verify_token)])
    def clear_demo() -> ServiceStatus:
        return app_state.delete_everything()

    # --- Stage 7 endpoints ---

    @app.get("/v1/quality/daily", response_model=DailyQualityResponse, dependencies=[Depends(verify_token)])
    def get_daily_quality() -> DailyQualityResponse:
        utterances = app_state.db.list_utterances(limit=100000)
        gaps = app_state.db.list_gaps()

        by_day: dict[str, list[StoredUtterance]] = {}
        for u in utterances:
            day_str = u.timestamp.astimezone(timezone.utc).date().isoformat()
            by_day.setdefault(day_str, []).append(u)

        gaps_by_day: dict[str, list[str]] = {}
        for g in gaps:
            day_str = g.started_at.astimezone(timezone.utc).date().isoformat()
            gaps_by_day.setdefault(day_str, []).append(g.reason)

        all_days = sorted(set(by_day.keys()) | set(gaps_by_day.keys()), reverse=True)
        rows: list[DailyQualityRow] = []
        for day_str in all_days:
            items = by_day.get(day_str, [])
            day_gaps = gaps_by_day.get(day_str, [])
            usable_min = round(sum(u.duration_seconds for u in items) / 60.0, 2)
            mean_conf = round(float(np.mean([u.transcript_confidence for u in items])), 3) if items else 0.0
            mean_noise = round(float(np.mean([u.features.noise_floor_dbfs for u in items])), 2) if items else 0.0
            mean_snr = round(float(np.mean([u.features.snr_db for u in items])), 2) if items else 0.0
            qual = "good" if mean_snr >= 15.0 else ("fair" if mean_snr >= 8.0 else ("noisy" if items else "no_speech"))
            rows.append(
                DailyQualityRow(
                    day_date=day_str,
                    usable_minutes=usable_min,
                    utterance_count=len(items),
                    mean_confidence=mean_conf,
                    mean_noise_floor_dbfs=mean_noise,
                    mean_snr_db=mean_snr,
                    audio_quality=qual,
                    gap_count=len(day_gaps),
                    gap_reasons=day_gaps,
                )
            )
        return DailyQualityResponse(
            accepted_segments=app_state.accepted_segments,
            discarded_segments=app_state.discarded_segments,
            days=rows,
        )

    @app.get("/v1/reports/weekly/feedback", dependencies=[Depends(verify_token)])
    def get_all_report_feedback() -> dict[str, dict[str, str]]:
        return app_state.db.get_report_feedback()

    @app.post("/v1/reports/weekly/{report_id}/feedback", dependencies=[Depends(verify_token)])
    def set_report_feedback(report_id: str, req: ReportFeedbackRequest) -> dict[str, str]:
        app_state.db.set_report_feedback(report_id, req.status, req.matched_experience, req.note)
        return {
            "report_id": report_id,
            "status": req.status,
            "matched_experience": req.matched_experience,
        }

    @app.get("/v1/health/local", response_model=LocalHealthResponse, dependencies=[Depends(verify_token)])
    def get_local_health() -> LocalHealthResponse:
        warnings: list[str] = []
        gaps = app_state.db.list_gaps()
        has_recent_crash = any(g.reason == "crash" for g in gaps[-3:]) if gaps else False
        unexpected_stop = (not app_state.mic_available and app_state.listening_state == ListeningState.LISTENING) or has_recent_crash
        if not app_state.mic_available and app_state.listening_state == ListeningState.LISTENING:
            warnings.append("Microphone is unavailable while listening is active.")
        if has_recent_crash:
            warnings.append("A recent crash gap was logged; verify continuous monitoring.")

        usage = shutil.disk_usage(app_state.state_dir)
        free_gb = round(usage.free / (1024.0 ** 3), 2)
        low_storage = free_gb < 5.0
        if low_storage:
            warnings.append(f"Low disk storage: {free_gb:.2f} GB free (< 5.0 GB).")

        ollama_ok = False
        deepseek_ready = False
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as resp:
                if resp.status == 200:
                    ollama_ok = True
                    body = resp.read().decode("utf-8", errors="ignore")
                    deepseek_ready = "deepseek-r1:8b-64k" in body or "deepseek-r1:8b" in body
        except Exception:
            ollama_ok = False

        if not ollama_ok:
            warnings.append("Local Ollama service (127.0.0.1:11434) is not reachable.")
        elif not deepseek_ready:
            warnings.append("deepseek-r1:8b-64k model not found in Ollama.")

        hermes_ok = (Path.home() / ".local" / "bin" / "hermes").exists()
        if not hermes_ok:
            warnings.append("Hermes CLI not found at ~/.local/bin/hermes.")

        return LocalHealthResponse(
            healthy=len(warnings) == 0,
            listening_unexpectedly_stopped=unexpected_stop,
            free_disk_gb=free_gb,
            low_storage_warning=low_storage,
            ollama_reachable=ollama_ok,
            deepseek_64k_ready=deepseek_ready,
            hermes_installed=hermes_ok,
            warnings=warnings,
        )

    return app


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("VPM_PORT", "8765"))
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")
