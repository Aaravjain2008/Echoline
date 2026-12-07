import Charts
import SwiftUI

struct PatternsView: View {
    @Bindable var service: LocalServiceClient
    @Binding var selectedFeature: String

    private let featureOptions: [(key: String, label: String)] = [
        ("speaking_pace_wpm", "Speaking Pace (wpm)"),
        ("pause_frequency_per_min", "Pause Frequency (/min)"),
        ("mean_pause_length_s", "Mean Pause Length (s)"),
        ("pitch_variation_st", "Pitch Variation (semitones)")
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Patterns (Me vs. My Usual)")
                        .font(AppFonts.custom(size: 24, weight: .semibold))
                        .foregroundStyle(AppColors.deepSlate)
                    Text("Compares daily medians against your personal baseline per language mix.")
                        .font(AppFonts.custom(size: 13))
                        .foregroundStyle(AppColors.darkTeal)
                }
                Spacer()
                if service.status.isDemo {
                    demoBadge
                }
                Button("Refresh") {
                    Task { await service.fetchPatterns() }
                }
                .buttonStyle(.bordered)
                .tint(AppColors.darkTeal)
            }

            if let patterns = service.patterns {
                if let reason = patterns.learningReason {
                    Text(reason)
                        .font(AppFonts.custom(size: 13, weight: .medium))
                        .foregroundStyle(AppColors.deepSlate)
                        .padding(12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(AppColors.mint.opacity(0.45), in: RoundedRectangle(cornerRadius: 10))
                }

                Picker("Feature", selection: $selectedFeature) {
                    ForEach(featureOptions, id: \.key) { opt in
                        Text(opt.label).tag(opt.key)
                    }
                }
                .pickerStyle(.segmented)

                if patterns.dailySummaries.isEmpty {
                    Text("No daily summaries collected yet for '\(patterns.languageMix)'.")
                        .font(AppFonts.custom(size: 14))
                        .foregroundStyle(AppColors.darkTeal)
                        .padding(.top, 20)
                } else {
                    let baseFeature = patterns.baseline?.features[selectedFeature]
                    Chart {
                        ForEach(patterns.dailySummaries) { day in
                            let val = day.medians[selectedFeature] ?? 0.0
                            LineMark(
                                x: .value("Day", day.dayDate),
                                y: .value("Median", val)
                            )
                            .foregroundStyle(AppColors.darkTeal)
                            PointMark(
                                x: .value("Day", day.dayDate),
                                y: .value("Median", val)
                            )
                            .foregroundStyle(AppColors.tealAccent)
                        }
                        if let base = baseFeature {
                            RuleMark(y: .value("Baseline", base.median))
                                .foregroundStyle(AppColors.deepSlate)
                                .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [5, 4]))
                                .annotation(position: .top, alignment: .leading) {
                                    Text("Baseline: \(String(format: "%.2f", base.median)) ± \(String(format: "%.2f", base.robustSpread))")
                                        .font(AppFonts.custom(size: 11, weight: .medium))
                                        .foregroundStyle(AppColors.deepSlate)
                                }
                        }
                    }
                    .frame(height: 260)
                    .padding(14)
                    .background(Color.white, in: RoundedRectangle(cornerRadius: 12))
                    .overlay(RoundedRectangle(cornerRadius: 12).stroke(AppColors.mint, lineWidth: 1))
                }
            } else {
                Text("Loading patterns...")
                    .font(AppFonts.custom(size: 14))
                    .foregroundStyle(AppColors.darkTeal)
            }

            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(32)
        .background(AppColors.background)
        .onAppear {
            Task { await service.fetchPatterns() }
        }
    }

    private var demoBadge: some View {
        Text("DEMO DATA")
            .font(AppFonts.custom(size: 11, weight: .bold))
            .foregroundStyle(AppColors.background)
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(Color.orange, in: Capsule())
    }
}

struct WeeklyReportsView: View {
    @Bindable var service: LocalServiceClient

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Weekly Reports")
                        .font(AppFonts.custom(size: 24, weight: .semibold))
                        .foregroundStyle(AppColors.deepSlate)
                    Text("1-week statistical summaries with coverage, uncertainty, and PDF export.")
                        .font(AppFonts.custom(size: 13))
                        .foregroundStyle(AppColors.darkTeal)
                }
                Spacer()
                Button("Generate Current Week") {
                    Task { await service.generateWeeklyReport() }
                }
                .buttonStyle(.borderedProminent)
                .tint(AppColors.darkTeal)
            }

            if service.weeklyReports.isEmpty {
                Text("No weekly reports generated yet. Use 'Generate Current Week' or run Demo Mode to preview.")
                    .font(AppFonts.custom(size: 14))
                    .foregroundStyle(AppColors.darkTeal)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        ForEach(service.weeklyReports) { report in
                            VStack(alignment: .leading, spacing: 10) {
                                HStack {
                                    Text("\(report.weekStart) to \(report.weekEnd)")
                                        .font(AppFonts.custom(size: 16, weight: .semibold))
                                        .foregroundStyle(AppColors.deepSlate)
                                    if report.isDemo {
                                        Text("DEMO")
                                            .font(AppFonts.custom(size: 10, weight: .bold))
                                            .foregroundStyle(.white)
                                            .padding(.horizontal, 8)
                                            .padding(.vertical, 2)
                                            .background(Color.orange, in: Capsule())
                                    }
                                    if report.stillLearning {
                                        Text("STILL LEARNING")
                                            .font(AppFonts.custom(size: 10, weight: .bold))
                                            .foregroundStyle(AppColors.deepSlate)
                                            .padding(.horizontal, 8)
                                            .padding(.vertical, 2)
                                            .background(AppColors.mint, in: Capsule())
                                    }
                                    Spacer()
                                    Button(service.explainingReportId == report.reportId ? "Explaining..." : "Explain (Hermes + DeepSeek)") {
                                        Task { await service.explainWeeklyReport(reportId: report.reportId) }
                                    }
                                    .disabled(service.explainingReportId != nil)
                                    .buttonStyle(.bordered)
                                    .tint(AppColors.darkTeal)

                                    Button("Export PDF") {
                                        Task {
                                            if let data = await service.exportWeeklyReportPDF(reportId: report.reportId) {
                                                let panel = NSSavePanel()
                                                panel.nameFieldStringValue = "\(report.reportId).pdf"
                                                if panel.runModal() == .OK, let url = panel.url {
                                                    try? data.write(to: url)
                                                }
                                            }
                                        }
                                    }
                                    .buttonStyle(.bordered)
                                    .tint(AppColors.darkTeal)
                                }

                                Text(report.templateNarrative)
                                    .font(AppFonts.custom(size: 13))
                                    .foregroundStyle(AppColors.deepSlate)

                                if let exp = service.explanationsByReportId[report.reportId] {
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(exp.usedFallback ? "Validated Explanation (Fixed Template Fallback)" : "Validated Explanation (Hermes + DeepSeek)")
                                            .font(AppFonts.custom(size: 12, weight: .semibold))
                                            .foregroundStyle(AppColors.darkTeal)
                                        Text(exp.text)
                                            .font(AppFonts.custom(size: 13))
                                            .foregroundStyle(AppColors.deepSlate)
                                        if !exp.failures.isEmpty {
                                            Text("Checks triggered fallback: \(exp.failures.joined(separator: ", "))")
                                                .font(AppFonts.custom(size: 11))
                                                .foregroundStyle(.orange)
                                        }
                                    }
                                    .padding(10)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .background(AppColors.mint.opacity(0.25), in: RoundedRectangle(cornerRadius: 8))
                                }

                                Text("Coverage: \(report.usableDaysInWindow) days, \(String(format: "%.1f", report.totalUsableMinutesInWindow)) min, \(report.gapCountInWindow) gaps • \(report.uncertaintyNote)")
                                    .font(AppFonts.custom(size: 12))
                                    .foregroundStyle(AppColors.darkTeal)

                                ForEach(report.flags) { flag in
                                    HStack {
                                        VStack(alignment: .leading, spacing: 2) {
                                            Text("[\(flag.findingId)] \(flag.featureLabel): \(flag.measuredDescription)")
                                                .font(AppFonts.custom(size: 13, weight: .semibold))
                                                .foregroundStyle(AppColors.deepSlate)
                                            Text("Days: \(flag.flaggedDays.joined(separator: ", ")) • Week \(flag.weekMedian) vs Baseline \(flag.baselineMedian)")
                                                .font(AppFonts.custom(size: 12))
                                                .foregroundStyle(AppColors.darkTeal)
                                        }
                                        Spacer()
                                        Button(flag.markedWrong ? "Marked Wrong" : "Mark as Wrong") {
                                            Task {
                                                await service.markFlagWrong(
                                                    findingId: flag.findingId,
                                                    markedWrong: !flag.markedWrong,
                                                    reason: "Marked by user"
                                                )
                                            }
                                        }
                                        .buttonStyle(.bordered)
                                        .tint(flag.markedWrong ? .orange : AppColors.darkTeal)
                                    }
                                    .padding(10)
                                    .background(AppColors.mint.opacity(0.25), in: RoundedRectangle(cornerRadius: 8))
                                }

                                Text(report.disclaimer)
                                    .font(AppFonts.custom(size: 11))
                                    .foregroundStyle(AppColors.darkTeal)

                                Divider()

                                HStack(spacing: 8) {
                                    Text("Self-test check:")
                                        .font(AppFonts.custom(size: 12, weight: .semibold))
                                        .foregroundStyle(AppColors.deepSlate)
                                    ForEach(["ok", "wrong", "unclear"], id: \.self) { st in
                                        let current = service.reportFeedback[report.reportId]?.status
                                        Button(st.capitalized) {
                                            let matched = service.reportFeedback[report.reportId]?.matchedExperience ?? "unsure"
                                            Task { await service.submitReportFeedback(reportId: report.reportId, status: st, matchedExperience: matched) }
                                        }
                                        .buttonStyle(.bordered)
                                        .tint(current == st ? AppColors.darkTeal : AppColors.mint)
                                    }
                                    Spacer()
                                    Text("Experience:")
                                        .font(AppFonts.custom(size: 12, weight: .semibold))
                                        .foregroundStyle(AppColors.deepSlate)
                                    ForEach([("matched", "Matched"), ("did_not_match", "Did Not Match"), ("unsure", "Unsure")], id: \.0) { pair in
                                        let current = service.reportFeedback[report.reportId]?.matchedExperience
                                        Button(pair.1) {
                                            let st = service.reportFeedback[report.reportId]?.status ?? "ok"
                                            Task { await service.submitReportFeedback(reportId: report.reportId, status: st, matchedExperience: pair.0) }
                                        }
                                        .buttonStyle(.bordered)
                                        .tint(current == pair.0 ? AppColors.darkTeal : AppColors.mint)
                                    }
                                }
                            }
                            .padding(16)
                            .background(Color.white, in: RoundedRectangle(cornerRadius: 12))
                            .overlay(RoundedRectangle(cornerRadius: 12).stroke(AppColors.mint, lineWidth: 1))
                        }
                    }
                }
            }
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(32)
        .background(AppColors.background)
        .onAppear {
            Task {
                await service.fetchWeeklyReports()
                await service.fetchReportFeedback()
            }
        }
    }
}

struct DataQualityView: View {
    @Bindable var service: LocalServiceClient

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Daily Data Quality & Local Health")
                        .font(AppFonts.custom(size: 24, weight: .semibold))
                        .foregroundStyle(AppColors.deepSlate)
                    Text("Speech minutes, gaps and causes, transcription confidence, speaker-filter rejections, and noise level.")
                        .font(AppFonts.custom(size: 13))
                        .foregroundStyle(AppColors.darkTeal)
                }
                Spacer()
                Button("Refresh") {
                    Task {
                        await service.fetchDailyQuality()
                        await service.fetchLocalHealth()
                    }
                }
                .buttonStyle(.bordered)
                .tint(AppColors.darkTeal)
            }

            if let health = service.localHealth {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Image(systemName: health.healthy ? "checkmark.shield.fill" : "exclamationmark.triangle.fill")
                            .foregroundStyle(health.healthy ? AppColors.darkTeal : .orange)
                        Text(health.healthy ? "Local System Healthy (Free disk: \(String(format: "%.1f", health.freeDiskGb)) GB)" : "Local Health Warnings")
                            .font(AppFonts.custom(size: 14, weight: .semibold))
                            .foregroundStyle(AppColors.deepSlate)
                    }
                    ForEach(health.warnings, id: \.self) { w in
                        Text("• \(w)")
                            .font(AppFonts.custom(size: 12))
                            .foregroundStyle(.orange)
                    }
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(health.healthy ? AppColors.mint.opacity(0.35) : Color.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 10))
            }

            if let dq = service.dailyQuality {
                HStack(spacing: 16) {
                    Text("Speaker filter accepted: \(dq.acceptedSegments)")
                    Text("Speaker filter rejected (discarded): \(dq.discardedSegments)")
                }
                .font(AppFonts.custom(size: 13, weight: .medium))
                .foregroundStyle(AppColors.darkTeal)

                if dq.days.isEmpty {
                    Text("No daily quality records yet.")
                        .font(AppFonts.custom(size: 14))
                        .foregroundStyle(AppColors.darkTeal)
                } else {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 10) {
                            ForEach(dq.days) { day in
                                VStack(alignment: .leading, spacing: 4) {
                                    HStack {
                                        Text(day.dayDate)
                                            .font(AppFonts.custom(size: 15, weight: .semibold))
                                            .foregroundStyle(AppColors.deepSlate)
                                        Spacer()
                                        Text("\(String(format: "%.1f", day.usableMinutes)) min • \(day.utteranceCount) segments")
                                            .font(AppFonts.custom(size: 13, weight: .medium))
                                            .foregroundStyle(AppColors.darkTeal)
                                    }
                                    Text("Confidence: \(String(format: "%.2f", day.meanConfidence)) • Noise floor: \(String(format: "%.1f", day.meanNoiseFloorDbfs)) dBFS • SNR: \(String(format: "%.1f", day.meanSnrDb)) dB (\(day.audioQuality))")
                                        .font(AppFonts.custom(size: 12))
                                        .foregroundStyle(AppColors.darkTeal)
                                    Text("Gaps: \(day.gapCount) \(day.gapReasons.isEmpty ? "" : "(\(day.gapReasons.joined(separator: ", ")))")")
                                        .font(AppFonts.custom(size: 12))
                                        .foregroundStyle(AppColors.deepSlate)
                                }
                                .padding(12)
                                .background(Color.white, in: RoundedRectangle(cornerRadius: 10))
                                .overlay(RoundedRectangle(cornerRadius: 10).stroke(AppColors.mint, lineWidth: 1))
                            }
                        }
                    }
                }
            }
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(32)
        .background(AppColors.background)
        .onAppear {
            Task {
                await service.fetchDailyQuality()
                await service.fetchLocalHealth()
            }
        }
    }
}

struct JournalView: View {
    @Bindable var service: LocalServiceClient
    @Binding var noteTag: String
    @Binding var noteText: String

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Journal & Context")
                .font(AppFonts.custom(size: 24, weight: .semibold))
                .foregroundStyle(AppColors.deepSlate)
            Text("Log context like illness, poor sleep, or a new microphone so weekly reports include it.")
                .font(AppFonts.custom(size: 13))
                .foregroundStyle(AppColors.darkTeal)

            HStack(spacing: 10) {
                Picker("Tag", selection: $noteTag) {
                    Text("Poor sleep").tag("poor_sleep")
                    Text("Illness").tag("illness")
                    Text("New microphone").tag("new_microphone")
                    Text("Other").tag("other")
                }
                .frame(width: 170)

                TextField("Context note...", text: $noteText)
                    .textFieldStyle(.roundedBorder)

                Button("Save Note") {
                    let trimmed = noteText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !trimmed.isEmpty else { return }
                    let today = ISO8601DateFormatter().string(from: Date()).prefix(10)
                    Task {
                        await service.addNote(dayDate: String(today), tag: noteTag, text: trimmed)
                        noteText = ""
                    }
                }
                .buttonStyle(.borderedProminent)
                .tint(AppColors.darkTeal)
            }

            Divider()

            if service.userNotes.isEmpty {
                Text("No context notes yet.")
                    .font(AppFonts.custom(size: 14))
                    .foregroundStyle(AppColors.darkTeal)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(service.userNotes) { note in
                            VStack(alignment: .leading, spacing: 4) {
                                Text("\(note.dayDate) • \(note.tag)")
                                    .font(AppFonts.custom(size: 12, weight: .semibold))
                                    .foregroundStyle(AppColors.darkTeal)
                                Text(note.noteText)
                                    .font(AppFonts.custom(size: 14))
                                    .foregroundStyle(AppColors.deepSlate)
                            }
                            .padding(12)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(Color.white, in: RoundedRectangle(cornerRadius: 10))
                            .overlay(RoundedRectangle(cornerRadius: 10).stroke(AppColors.mint, lineWidth: 1))
                        }
                    }
                }
            }
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(32)
        .background(AppColors.background)
        .onAppear {
            Task { await service.fetchNotes() }
        }
    }
}
