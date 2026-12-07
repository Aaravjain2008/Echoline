# Self-Test Protocol (Stage 7 — 3 Weeks or Longer)

> [!IMPORTANT]
> **Research Prototype Only.** This self-test evaluates software reliability (uptime, data coverage, gap logging, speaker filtering, and report generation). It does **not** test clinical accuracy, diagnose any condition, or replace medical care.
> **Threshold Freeze Rule:** Do **not** change VAD, speaker-verification, or statistical deviation thresholds during the self-test. Record any issues for post-test evaluation only.

---

## 1. Pre-Test Setup Checklist
1. **Verify frozen build**: Confirm the app version (`0.7.0-selftest-frozen`) and SHA-256 code hash in `README.md`.
2. **Clear any demo data**: If you previously ran Demo Mode, click **Clear Demo Data** (or **Delete Everything** in the **Privacy** tab) before starting Day 1.
3. **Grant microphone permission**: Open `VoicePatternMonitor.app` and allow macOS Microphone access when prompted.
4. **Explicit consent & voice enrolment**:
   - Read and accept the local recording consent (remembering people nearby).
   - Complete the 5-second voice enrolment in a quiet room at your normal speaking distance.
5. **Select language mode**: Choose `English` (or `Hindi` / `Mixed`) on the `Today` tab.
6. **Set emergency contacts**: Open **Help & Helplines** in the sidebar and add at least one personal emergency contact.
7. **Verify local health check**: Confirm the `Today` / `Data Quality` health banner shows no unexpected stop, low storage, or model-service warnings. (For Stage 6 explanations, ensure Ollama is running with `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0`.)

---

## 2. Daily Routine (Days 1–21+)
1. **Keep the monitor running**: Leave `VoicePatternMonitor.app` running in the menu bar while your Mac is awake. Closing or minimizing the window keeps it active.
2. **Collect natural speech**: Aim for at least **5 minutes per day** of your normal speech across the day (Phase 1 requires >= 10 days with >= 5 minutes each by Day 14 to form a provisional baseline).
3. **Pause when appropriate**: One-click the menu bar icon (or click **Pause**) whenever other people are speaking nearby or you want privacy.
4. **Check Data Quality once daily**: Open the **Data Quality** tab to verify:
   - Minutes of your speech recorded today
   - Logged gaps and their causes (`user_pause`, `sleep`, `no_microphone`, `crash`)
   - Mean transcription confidence and background noise / SNR
   - Speaker-filter rejections (confirming other voices are discarded)

---

## 3. Logging Events & Reviewing Weekly Reports
- **Journal & Context tab**: Whenever any of the following occur, add a dated note:
  - `illness` (cold, sore throat, fatigue)
  - `poor_sleep`
  - `new_microphone` (headset, external mic, or different room)
  - `other` (travel, noisy room, unusual schedule)
- **Weekly Reports (Day 7, Day 14, Day 21+)**:
  - Review each 1-week report and optionally run **Explain (Hermes + DeepSeek)**.
  - For every flag and weekly report, mark whether it was **OK**, **Wrong**, or **Unclear**, and record whether it **Matched**, **Did Not Match**, or **Unsure** relative to your lived experience.
  - Export a weekly PDF if desired.

---

## 4. When to Stop
- **Planned completion**: After at least **21 days** (3 full weeks: 2 weeks learning + 1+ week monitoring).
- **Stop early** if:
  - You experience any discomfort or stress from monitoring.
  - You have any privacy concern about people nearby.
  - The app crashes repeatedly, drains battery excessively, or fails to discard other speakers.
- To stop completely: click **Quit** in the menu bar menu. To erase all stored data at any time, use **Delete Everything** in the **Privacy** tab.
