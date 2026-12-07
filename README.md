# Voice Pattern Monitor (Research Prototype)

> [!IMPORTANT]
> **Research Prototype Only.** This software does **not** diagnose, name emotions or disorders, or judge whether someone needs medical or mental-health treatment. "No change detected" never means the user is well.

---

## What It Does
- Runs locally on an Apple Silicon MacBook (no cloud APIs, no telemetry, no network use after model downloads).
- Listens continuously while the Mac is awake until paused or stopped, living in the macOS menu bar when minimized or closed.
- Logs recording gaps (sleep, pause, crash, missing microphone) and never treats gaps as silence or user change.
- Enrols the user's voice at setup and discards other or uncertain speakers without storing their text or features.
- Transcribes the user's speech locally (English first, Hindi and mixed speech configurable) and extracts acoustic and timing features:
  - **Flagged features only**: speaking pace, pause frequency and length, pitch variation.
  - **Quality context**: loudness and background noise (not flagged, used to account for microphone distance/environment).
  - **Metadata**: timestamp, duration, language, transcript confidence, audio quality.
- **Phase 1 (Days 1–14, Learning)**: No alerts. Shows progress and usable speech collected. Day 7 produces a first 1-week summary marked as still learning. Day 14 builds a provisional baseline only if at least 10 days each have >= 5 minutes of the user's speech; otherwise continues learning and explains why.
- **Phase 2 (Monitoring)**: Flags a feature only if its daily median is more than 2 robust deviations (MAD-based) from baseline on at least 3 of the last 7 days. Produces a 1-week report every 7 days with numbers, data coverage, uncertainty, and week-over-week comparison. Supports user context notes (illness, poor sleep, new mic) and marking false flags without silently absorbing flagged weeks into the baseline.
- **Local LLM Explanations (Stage 6)**: Uses **Hermes Agent** + **Ollama (`deepseek-r1:8b`, >= 64,000 token context)** strictly to explain structured, ID-tagged statistical findings via read-only tools, validated by deterministic code checks and a fixed template fallback.

## What It Does Not Do
- Does **not** connect to Apple Watch, HealthKit, cameras, or any cloud API.
- Does **not** provide diagnoses, emotion labels, urgency ratings, medical-attention ratings, or clinician dashboards.
- Does **not** store raw audio after processing.
- Does **not** let the language model calculate statistics, access shell/web/messaging tools, or write the Help/emergency-contacts screen.

---

## Architecture
- **Frontend**: Native macOS **SwiftUI** + AppKit (`NSStatusItem`) app built with Swift Package Manager (`.app` bundle with `Info.plist` and ad-hoc code signing).
- **Local Service**: Python 3.11 **FastAPI** service bound exclusively to `127.0.0.1` with a per-launch local bearer token.
- **Audio & Analysis Pipeline**:
  1. Microphone capture (`AVFoundation` / `sounddevice`)
  2. Voice Activity Detection (`silero-vad`, ONNX/Torch)
  3. Speaker Verification (`speechbrain` `spkrec-ecapa-voxceleb`) — non-user/uncertain segments discarded immediately
  4. Local Transcription (`mlx-whisper`)
  5. Acoustic Feature Extraction (`praat-parselmouth` + `librosa` / `numpy` / `scipy`)
  6. Encrypted Storage (`SQLite` + `SQLCipher` via `sqlcipher3`, key stored in macOS Keychain)
  7. Deterministic Baseline & Robust Statistics (`numpy`, `pandas`, `scipy`, `pydantic`)
  8. Weekly Report & PDF Export (`reportlab`, `apscheduler`, Swift Charts)
  9. Explanation Layer (Stage 6): Hermes Agent + Ollama `deepseek-r1:8b` (>= 64k context) with read-only tools (`get_baseline_summary`, `get_week_features`, `get_flags`, `get_user_notes`, `get_data_coverage`) and strict citation/fact verification.

---

## How Hermes and DeepSeek Are Used
- Statistics code performs **all** calculations, robust deviation checks, and flagging. The learned pattern lives in the encrypted baseline database, not in model weights.
- Neither Hermes nor DeepSeek is retrained.
- Hermes runs with **only** 5 read-only database query tools; shell, web, messaging, and memory tools are disabled.
- DeepSeek (`deepseek-r1:8b` via Ollama) is configured with `num_ctx >= 65536` (verified via `ollama ps`). `<think>` blocks are stripped and never shown in the UI or reports.
- Every sentence about the user must cite a finding ID; code verifies every number, date, and ID against the database and blocks diagnoses, emotion labels, causal claims, or medical advice. Any check failure falls back to a fixed template report.

---

## Supporting Libraries & Licences (Verified in Stage 0)
| Component | Purpose | Licence |
|---|---|---|
| SwiftUI / AVFoundation / Charts / Security | Native macOS UI, menu bar, audio, charts, Keychain | Apple SDK |
| `fastapi` + `uvicorn` | Local HTTP API (`127.0.0.1` + local token) | MIT |
| `pydantic` | Strict schema validation for API & LLM outputs | MIT |
| `silero-vad` | Lightweight Voice Activity Detection | MIT |
| `speechbrain` | Speaker verification (`spkrec-ecapa-voxceleb`) | Apache-2.0 |
| `mlx-whisper` | On-device Apple Silicon transcription | MIT |
| `praat-parselmouth` | Praat pitch, pause, and acoustic measurements | GPL-3.0 |
| `librosa` | Audio signal utilities, loudness/noise context | ISC |
| `numpy` / `pandas` / `scipy` / `scikit-learn` | Robust statistics (median, MAD), signal math | BSD-3-Clause |
| `sqlcipher3` + `sqlcipher` | Encrypted SQLite database | BSD-3-Clause |
| `apscheduler` | Scheduled 7-day summaries and maintenance | MIT |
| `reportlab` | Local PDF weekly report export | BSD |
| `pytest` / `XCTest` / `uv` | Testing and Python 3.11 environment management | MIT / Apache-2.0 |
| Ollama + `deepseek-r1:8b` | Local LLM runtime and reasoning model | MIT (Ollama & DeepSeek-R1) |
| Hermes Agent | Tool-calling orchestration for explanations | MIT |

---

## Privacy
- Explicit consent screen at setup, including a reminder about people nearby.
- 100% local execution; no telemetry and no network requests after initial model downloads.
- Raw audio is deleted from memory/disk immediately after processing.
- Database is encrypted with SQLCipher; the encryption key is stored in the macOS Keychain.
- Users can view, export, and delete transcripts, or use a single **"Delete Everything"** control.

---

## Setup & Run Steps (macOS)
1. **Python service (`backend/`)**:
   ```bash
   cd backend
   uv sync --python 3.11
   uv run pytest -v
   ```
2. **Build the native macOS `.app` bundle**:
   ```bash
   ./scripts/build_app.sh
   open build/VoicePatternMonitor.app
   ```
   *(The app automatically starts the local FastAPI service on `127.0.0.1:8765` with a per-launch bearer token and stops it on Quit.)*

---

## Current Stage
**Stage 7 — Self-Test Preparation Complete & Version Frozen (`0.7.0-selftest-frozen`) — Ready for User's 3-Week+ Self-Test**

- **Frozen Version**: `0.7.0-selftest-frozen`
- **Frozen Code SHA-256 Hash** (`backend/app/`, `macos/VoicePatternMonitor/Sources/`, `SELF_TEST_PROTOCOL.md`):
  `7db88dae869d4cae2d1c6af0acd63fafcaa767efe807cd799d366e04c3512168`
- **Self-Test Protocol**: See [SELF_TEST_PROTOCOL.md](SELF_TEST_PROTOCOL.md) (do not tune thresholds until the 3-week+ self-test is complete).

### Stage 7 & Stage 6 KV-Cache Update Results
- **Full Pytest Suite (`cd backend && uv run pytest -v -s`)**: **22/22 passed** in 318.70s.
- **`test_stage7_daily_quality_report_feedback_and_health`**: Verified `/v1/quality/daily` (speech minutes, gaps & causes, confidence, noise floor, SNR, speaker-filter counts), `/v1/reports/weekly/{id}/feedback` (`ok`/`wrong`/`unclear` + `matched`/`did_not_match`/`unsure`), and `/v1/health/local` (unexpected stop/crash, low storage, local Ollama/Hermes checks).
- **Ollama KV-Cache Fix (`OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`)**:
  - `ollama ps` now reports `deepseek-r1:8b-64k | 10 GB | 100% GPU | CONTEXT: 65536` (down from 15 GB / 26% CPU spill).
  - Multi-turn Hermes tool-calling at 65,536 context still exceeded the 240s timeout on 16 GB M5 (`used_fallback=True`, `failures=['hermes_timeout']`), cleanly triggering the fixed template fallback.
- **macOS `.app` build (`./scripts/build_app.sh` + `codesign --verify --deep --strict`)**: Passed (14.24s) with `DataQualityView`, report feedback controls, and `0.7.0-selftest-frozen` bundle version.

### Stage 6 Test & Measurement Results
- **Ollama `deepseek-r1:8b-64k` (`num_ctx 65536`) verified via `ollama ps`**:
  - `NAME: deepseek-r1:8b-64k | SIZE: 15 GB | PROCESSOR: 26%/74% CPU/GPU | CONTEXT: 65536 | RUNNER: llamacpp`
- **Hermes Agent (`v0.23.6`) + 5 Read-Only MCP Tools (`backend/app/hermes_mcp_server.py`)**:
  - `test_mcp_server_exposes_only_five_readonly_tools`: **PASSED** — verified only `get_baseline_summary`, `get_week_features`, `get_flags`, `get_user_notes`, and `get_data_coverage` are exposed; all built-in Hermes toolsets (`web`, `browser`, `terminal`, `file`, `memory`, `cronjob`, etc.) and `memory_enabled`/`user_profile_enabled` are disabled.
- **Hallucination & Citation Guard (`backend/app/hallucination_guard.py`)**:
  - `test_adversarial_and_empty_data_hallucination_guard`: **PASSED** — caught **10/10** adversarial inputs (empty reply, `<think>`-only, missing citation, unknown ID, fabricated number, fabricated date, diagnosis, emotion label, causal claim, medical advice) plus empty-data missing `"not enough data"`, falling back to `template_narrative`.
- **Live Hermes + `deepseek-r1:8b-64k` Integration (`test_live_hermes_and_deepseek_64k_integration`)**:
  - **Observed bottleneck on 16 GB Unified Memory**: At 65,536 context with default FP16 KV cache, `deepseek-r1:8b-64k` uses **15 GB**, spills **26% to CPU**, and hit the 120s timeout (`failures=['hermes_timeout']`, cleanly triggering template fallback). Proposed fix: enable `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0` (awaiting user approval).
- **macOS `.app` build (`./scripts/build_app.sh` + `codesign --verify --deep --strict`)**: Passed (5.80s) with `Explain (Hermes + DeepSeek)` button and fallback display in `WeeklyReportsView`.

### Stage 5 Test Results
- **Full Pytest Suite (`cd backend && uv run pytest -v -s`)**: **18/18 passed** in 19.66s (including Stage 4 DB-import fix removing eager `create_app()` at module import time).
- **`test_phase1_learning_rules_and_language_separation`**: Verified Day 7 summary (`still_learning=True`, 0 flags), Day 14 stays learning when only 7/10 days have >= 5 min usable speech, builds provisional baseline once 10 qualifying days are reached, and isolates `en` vs. `hi` baselines.
- **`test_planted_changes_detected_and_loudness_never_flagged`**: Verified planted slower pace + longer pauses on 4 of 7 days are flagged (`"slower than your usual"`), while large loudness/SNR shifts are never flagged.
- **`test_no_change_synthetic_weeks_false_alarm_count`**: Evaluated 10 synthetic no-change monitoring weeks; **false alarms = 0**, with explicit `"No change detected never means the user is well"` disclaimer present.
- **`test_demo_mode_pdf_export_and_flag_feedback`**: Verified 3-week clearly labelled `is_demo=True` simulation, marking a flag as wrong, and valid `%PDF-` export via ReportLab.
- **macOS `.app` build (`./scripts/build_app.sh` + `codesign --verify --deep --strict`)**: Passed (4.75s) with Swift Charts `PatternsView`, `WeeklyReportsView`, `JournalView`, and Demo Mode controls.

### Stage 4 Test Results
- **Full Pytest Suite (`cd backend && uv run pytest -v -s`)**: **14/14 passed** in 19.85s.
- **`test_sqlcipher_encrypts_at_rest_and_blocks_wrong_key`**: Verified plain `sqlite3` raises `DatabaseError` on `voice_monitor.db`, wrong SQLCipher key is rejected, and valid 256-bit hex key reads/writes cleanly.
- **`test_privacy_view_export_delete_and_delete_everything`**: Verified viewing transcripts, exporting JSON, deleting a single transcript, and `"Delete Everything"` wiping all tables and resetting consent/enrolment.
- **`test_zero_outbound_network_connections`**: Monkeypatched `socket.socket.connect` to fail on any non-loopback address; verified zero outbound network calls during startup, VAD, feature extraction, and DB writes.
- **Stability & Energy Soak (`cd backend && uv run python scripts/stability_test.py --seconds 15`)**:
  - `elapsed=15.01s | frames=410 | db_writes=7`
  - `CPU utilization: 1.14% | Max RSS: 381.9 MB -> 383.8 MB (+1.8 MB)`
  - *(Note: A full 24-hour unattended soak can be run locally with `--hours 24`; only the 15-second soak was executed in this session.)*
- **macOS `.app` build (`./scripts/build_app.sh` + `codesign --verify --deep --strict`)**: Passed (2.89s).

### Stage 3 Test Results (Known-Answer Recordings)
- **Full Pytest Suite (`cd backend && uv run pytest -v -s`)**: **11/11 passed** in 18.98s.
- **`test_pitch_variation_known_answers`**: Verified flat 150 Hz tone (`pitch_variation_st < 0.25`) vs. FM-modulated 120–180 Hz tone (`pitch_variation_st > 1.5`, > 5x flat).
- **`test_pause_count_and_length_known_answers`**: Verified exact `pause_count == 2` and `mean_pause_length_s` within `0.90–1.25s` on speech spliced with 0.80s and 1.20s silence gaps.
- **`test_speaking_pace_fast_vs_slow`**: Verified both `speaking_pace_wpm` and acoustic `syllable_nuclei_per_sec` scale proportionally (`> 1.25x`) between slow (`say -r 110`) and fast (`say -r 220`) recordings.
- **`test_transcription_and_quality_context`**: Verified `mlx-whisper` (`models/whisper-small-mlx`, offline) transcribes English speech with >= 80% word overlap and `confidence > 0.50`, and `snr_db` drops by > 8 dB under additive noise.
- **`test_language_mix_classification`**: Verified `"en"`, `"hi"`, and `"mixed"` classification.
- **macOS `.app` build (`./scripts/build_app.sh` + `codesign --verify --deep --strict`)**: Passed (3.05s).

### Stage 2 Test & Benchmark Results
- **Backend & Audio Pipeline Tests (`cd backend && uv run pytest -v -s`)**: **6/6 passed** in 13.69s (`test_health_is_accessible_without_token`, `test_status_requires_valid_bearer_token`, `test_consent_pause_resume_and_sleep_gaps`, `test_crash_gap_detected_from_unclean_heartbeat`, `test_silero_vad_ignores_silence_and_detects_speech`, `test_speaker_filter_enrolment_and_error_rate`).
- **Measured Speaker-Filter Error Rate (`speechbrain/spkrec-ecapa-voxceleb`, `similarity_threshold=0.50`)**:
  - **Scope**: 6 distinct macOS voices (`Samantha` enrolled; `Daniel`, `Karen`, `Rishi`, `Moira`, `Tessa` as other speakers), 3 same-speaker clips + 10 other-speaker clips.
  - **False Reject Rate (FRR)**: `0.000` (0/3)
  - **False Accept Rate (FAR)**: `0.000` (0/10)
  - **Average Error**: `0.000` (measured on clean synthesized speech; real-room microphone error rate will be measured in Stage 7).
  - *(Note: With initial uncalibrated `0.25` threshold, FAR was `0.400`; calibrated to `0.50` to prevent storing other speakers' speech.)*
- **macOS `.app` build (`./scripts/build_app.sh` + `codesign --verify --deep --strict`)**: Passed (20.12s).

### Stage 1 Test & Verification Results
- **Backend unit tests (`uv run pytest -v`)**: **3/3 passed** (`test_health_is_accessible_without_token`, `test_status_requires_valid_bearer_token`, `test_pause_and_resume_toggle_state_and_log_gap`).
- **macOS `.app` build (`./scripts/build_app.sh`)**: Built release binary (`VoicePatternMonitor.app`) with bundled `Figtree.ttf` (OFL-1.1), `Info.plist`, and ad-hoc code signature; `codesign --verify --deep --strict build/VoicePatternMonitor.app` passed.
- **Note on Swift unit tests**: `XCTest` and `TestingMacros` are not included in Apple Command Line Tools (`Xcode.app` is not installed); SwiftUI/AppKit compilation was verified via release `swift build`.

### Stage 0 Environment Check Results
- **Chip**: Apple M5 (`arm64`)
- **Memory**: 16 GB Unified Memory (`17,179,869,184` bytes)
- **Storage**: 460 GiB total, 170 GiB available
- **OS**: macOS 27.2 (Build `26B123`)
- **Swift**: Apple Swift 6.4 (`arm64-apple-macosx27.2.0`); `Xcode.app` is not installed (Command Line Tools only)
- **Python**: System `python3` 3.9.6; `uv` has `cpython-3.11.16-macos-aarch64-none` installed
- **Homebrew**: Installed; `ffmpeg` present; `sqlcipher` not yet installed
- **Ollama**: Client `0.40.16` installed; server not running; no models pulled yet
- **Hermes**: Not yet installed

---

## Known Limitations & Risks Flagged in Stage 0
1. **16 GB Unified Memory vs. 64k Context**: Running `deepseek-r1:8b` at `num_ctx >= 65536` simultaneously with `mlx-whisper`, `speechbrain`, and `silero-vad` will likely exceed 16 GB RAM and cause heavy swapping. Mitigation: run Ollama on-demand during report generation and unload models cleanly; test KV-cache quantization (`q8_0`) and exact memory footprint in Stage 6.
2. **No Xcode.app**: `xcodebuild` is unavailable. We will build the SwiftUI app using Swift Package Manager (`swift build`) and package a `.app` bundle with `Info.plist` and ad-hoc `codesign` for microphone & Keychain entitlements.
3. **Code-Switched Hindi/English Pace**: Transcript-based word rate can vary across Devanagari/Latin scripts; we will pair acoustic syllable-nuclei rate with transcript rate and compare each language mix only against its matching baseline.
