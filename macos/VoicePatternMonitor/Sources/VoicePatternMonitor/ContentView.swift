import SwiftUI

@MainActor
@Observable
final class MainUIState {
    var selectedTab: SidebarTab = .today
    var showHelp: Bool = false
    var confirmDeleteAll: Bool = false
    var selectedChartFeature: String = "speaking_pace_wpm"
    var noteTag: String = "poor_sleep"
    var noteText: String = ""
}

struct ContentView: View {
    @Bindable var service: LocalServiceClient
    @Bindable var uiState: MainUIState
    @Bindable var helpModel: HelpViewModel
    let isWindowHidden: Bool

    var body: some View {
        HStack(spacing: 0) {
            sidebar
            mainContent
        }
        .frame(minWidth: 880, minHeight: 600)
        .background(AppColors.background)
        .sheet(isPresented: $uiState.showHelp) {
            HelpView(model: helpModel, onDone: { uiState.showHelp = false })
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Voice Pattern")
                    .font(AppFonts.custom(size: 18, weight: .semibold))
                    .foregroundStyle(AppColors.background)
                Text("Local Research Prototype")
                    .font(AppFonts.custom(size: 12))
                    .foregroundStyle(AppColors.mint)
            }
            .padding(.horizontal, 16)
            .padding(.top, 22)
            .padding(.bottom, 16)

            ForEach(SidebarTab.allCases) { tab in
                let isSelected = uiState.selectedTab == tab
                Button {
                    uiState.selectedTab = tab
                } label: {
                    HStack(spacing: 10) {
                        Image(systemName: tab.iconName)
                            .frame(width: 18)
                        Text(tab.rawValue)
                            .font(AppFonts.custom(size: 14, weight: isSelected ? .semibold : .regular))
                        Spacer()
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .foregroundStyle(AppColors.background)
                    .background(
                        isSelected ? AppColors.deepSlate : Color.clear,
                        in: RoundedRectangle(cornerRadius: 8)
                    )
                }
                .buttonStyle(.plain)
                .padding(.horizontal, 10)
            }

            Spacer()

            HStack(spacing: 6) {
                Circle()
                    .fill(service.isConnected ? AppColors.mint : Color.orange.opacity(0.85))
                    .frame(width: 8, height: 8)
                Text(service.isConnected ? "Local service active" : "Standalone UI")
                    .font(AppFonts.custom(size: 12))
                    .foregroundStyle(AppColors.mint)
            }
            .padding(.horizontal, 18)
            .padding(.bottom, 4)

            Button {
                Task {
                    if service.status.isDemo {
                        await service.clearDemo()
                    } else {
                        await service.simulateDemoWeeks()
                    }
                }
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: service.status.isDemo ? "xmark.circle" : "sparkles")
                    Text(service.status.isDemo ? "Clear Demo Data" : "Demo Mode (3 Weeks)")
                        .font(AppFonts.custom(size: 12, weight: .medium))
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 7)
                .frame(maxWidth: .infinity, alignment: .leading)
                .foregroundStyle(AppColors.background)
                .background(service.status.isDemo ? Color.orange.opacity(0.8) : AppColors.deepSlate.opacity(0.65), in: RoundedRectangle(cornerRadius: 8))
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 12)
            .padding(.bottom, 6)

            Button {
                uiState.showHelp = true
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "lifepreserver")
                    Text("Help & Helplines")
                        .font(AppFonts.custom(size: 14, weight: .medium))
                    Spacer()
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .foregroundStyle(AppColors.deepSlate)
                .background(AppColors.mint, in: RoundedRectangle(cornerRadius: 8))
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 12)
            .padding(.bottom, 18)
        }
        .frame(width: 220)
        .frame(maxHeight: .infinity)
        .background(AppColors.darkTeal)
    }

    @ViewBuilder
    private var mainContent: some View {
        switch uiState.selectedTab {
        case .today:
            todayView
        case .dataQuality:
            DataQualityView(service: service)
        case .patterns:
            PatternsView(service: service, selectedFeature: $uiState.selectedChartFeature)
        case .weeklyReports:
            WeeklyReportsView(service: service)
        case .journal:
            JournalView(service: service, noteTag: $uiState.noteTag, noteText: $uiState.noteText)
        case .privacy:
            privacyView
        }
    }

    private var todayView: some View {
        let isPaused = service.status.listeningState == .paused
        let learningProgress = Double(service.status.learningDay) / Double(max(service.status.learningTotalDays, 1))

        return VStack(spacing: 18) {
            Spacer()

            ResonanceSphereView(
                isPaused: isPaused,
                voiceLevel: service.status.voiceLevel,
                learningProgress: learningProgress,
                showLearningRing: service.status.phase == .learning,
                isWindowHidden: isWindowHidden
            )

            VStack(spacing: 6) {
                Text(isPaused ? "Paused" : (service.status.micAvailable ? "Listening" : "Microphone Unavailable"))
                    .font(AppFonts.custom(size: 24, weight: .semibold))
                    .foregroundStyle(AppColors.deepSlate)

                Text(
                    service.status.phase == .learning
                        ? "Learning day \(service.status.learningDay) of \(service.status.learningTotalDays)"
                        : "Monitoring"
                )
                .font(AppFonts.custom(size: 15, weight: .medium))
                .foregroundStyle(AppColors.darkTeal)
            }

            if !service.status.consentGiven {
                consentCard
            } else if !service.status.enrolled {
                enrolmentCard
            } else {
                HStack(spacing: 12) {
                    Button {
                        Task { await service.togglePause() }
                    } label: {
                        Label(isPaused ? "Resume" : "Pause", systemImage: isPaused ? "play.fill" : "pause.fill")
                            .font(AppFonts.custom(size: 14, weight: .semibold))
                            .padding(.horizontal, 22)
                            .padding(.vertical, 10)
                            .foregroundStyle(AppColors.background)
                            .background(AppColors.darkTeal, in: Capsule())
                    }
                    .buttonStyle(.plain)
                }

                HStack(spacing: 14) {
                    statPill(title: "Usable today", value: String(format: "%.0fs", service.status.usableSpeechSecondsToday))
                    statPill(title: "Accepted", value: "\(service.status.acceptedSegments)")
                    statPill(title: "Other discarded", value: "\(service.status.discardedSegments)")
                    statPill(title: "Gaps", value: "\(service.status.gapCount)")
                }
                .padding(.top, 4)

                HStack(spacing: 8) {
                    Text("Language:")
                        .font(AppFonts.custom(size: 12, weight: .medium))
                        .foregroundStyle(AppColors.darkTeal)
                    ForEach(["en", "hi", "mixed"], id: \.self) { mode in
                        Button(mode == "en" ? "English" : (mode == "hi" ? "Hindi" : "Mixed")) {
                            Task { await service.setLanguageMode(mode) }
                        }
                        .buttonStyle(.bordered)
                        .tint(service.status.languageMode == mode ? AppColors.darkTeal : AppColors.mint)
                    }
                }

                if let latest = service.status.latestUtterance {
                    HStack(spacing: 12) {
                        statPill(title: "Pace", value: String(format: "%.0f wpm", latest.features.speakingPaceWpm))
                        statPill(title: "Pauses", value: String(format: "%.1f/min", latest.features.pauseFrequencyPerMin))
                        statPill(title: "Pitch var", value: String(format: "%.2f st", latest.features.pitchVariationSt))
                        statPill(title: "Quality", value: "\(latest.features.audioQuality) (\(String(format: "%.0f", latest.features.snrDb)) dB)")
                    }
                }
            }

            Spacer()

            Text("Closing or minimizing this window keeps the monitor in your menu bar. Research prototype — does not diagnose.")
                .font(AppFonts.custom(size: 12))
                .foregroundStyle(AppColors.darkTeal)
                .padding(.bottom, 16)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(.horizontal, 32)
        .background(AppColors.background)
    }

    private var consentCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Local Recording Consent")
                .font(AppFonts.custom(size: 16, weight: .semibold))
                .foregroundStyle(AppColors.deepSlate)
            Text("This prototype listens on your Mac while awake, discards other speakers, and deletes raw audio immediately. Please be mindful of people nearby who have not consented.")
                .font(AppFonts.custom(size: 13))
                .foregroundStyle(AppColors.darkTeal)
            Button("I Consent & Understand") {
                Task { await service.grantConsent() }
            }
            .buttonStyle(.borderedProminent)
            .tint(AppColors.darkTeal)
        }
        .padding(16)
        .frame(maxWidth: 480, alignment: .leading)
        .background(Color.white, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(AppColors.mint, lineWidth: 1))
    }

    private var enrolmentCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Enrol Your Voice")
                .font(AppFonts.custom(size: 16, weight: .semibold))
                .foregroundStyle(AppColors.deepSlate)
            Text("Speak naturally for 5 seconds so the speaker filter learns your voice and discards other speakers.")
                .font(AppFonts.custom(size: 13))
                .foregroundStyle(AppColors.darkTeal)
            if let msg = service.enrolmentMessage {
                Text(msg)
                    .font(AppFonts.custom(size: 12, weight: .medium))
                    .foregroundStyle(AppColors.darkTeal)
            }
            Button(service.isEnrolling ? "Recording..." : "Record 5s Voice Sample") {
                Task { await service.recordEnrolment() }
            }
            .disabled(service.isEnrolling)
            .buttonStyle(.borderedProminent)
            .tint(AppColors.darkTeal)
        }
        .padding(16)
        .frame(maxWidth: 480, alignment: .leading)
        .background(Color.white, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(AppColors.mint, lineWidth: 1))
    }

    private func statPill(title: String, value: String) -> some View {
        VStack(spacing: 2) {
            Text(value)
                .font(AppFonts.custom(size: 15, weight: .semibold))
                .foregroundStyle(AppColors.deepSlate)
            Text(title)
                .font(AppFonts.custom(size: 11))
                .foregroundStyle(AppColors.darkTeal)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(AppColors.mint.opacity(0.35), in: RoundedRectangle(cornerRadius: 8))
    }

    private func placeholderView(title: String, subtitle: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title)
                .font(AppFonts.custom(size: 24, weight: .semibold))
                .foregroundStyle(AppColors.deepSlate)
            Text(subtitle)
                .font(AppFonts.custom(size: 15))
                .foregroundStyle(AppColors.darkTeal)
                .frame(maxWidth: 520, alignment: .leading)
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(36)
        .background(AppColors.background)
    }

    private var privacyView: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Privacy & Local Controls")
                        .font(AppFonts.custom(size: 24, weight: .semibold))
                        .foregroundStyle(AppColors.deepSlate)
                    Text("SQLCipher encrypted storage • Key stored in macOS Keychain • Raw audio discarded immediately • 127.0.0.1 only.")
                        .font(AppFonts.custom(size: 13))
                        .foregroundStyle(AppColors.darkTeal)
                }
                Spacer()
                Button("Refresh") {
                    Task { await service.fetchTranscripts() }
                }
                .buttonStyle(.bordered)
                .tint(AppColors.darkTeal)

                Button("Export JSON") {
                    Task {
                        if let data = await service.exportTranscriptsData() {
                            let panel = NSSavePanel()
                            panel.nameFieldStringValue = "voice-pattern-export.json"
                            if panel.runModal() == .OK, let url = panel.url {
                                try? data.write(to: url)
                            }
                        }
                    }
                }
                .buttonStyle(.borderedProminent)
                .tint(AppColors.darkTeal)

                Button("Delete Everything") {
                    uiState.confirmDeleteAll = true
                }
                .buttonStyle(.borderedProminent)
                .tint(.red)
            }

            Divider()

            if service.transcripts.isEmpty {
                Text("No stored transcripts (\(service.status.storedUtteranceCount) in encrypted database).")
                    .font(AppFonts.custom(size: 14))
                    .foregroundStyle(AppColors.darkTeal)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(service.transcripts, id: \.timestamp) { item in
                            HStack(alignment: .top) {
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(item.transcriptText.isEmpty ? "(no speech text)" : item.transcriptText)
                                        .font(AppFonts.custom(size: 14, weight: .medium))
                                        .foregroundStyle(AppColors.deepSlate)
                                    Text("\(item.timestamp) • \(item.languageMix) • \(String(format: "%.1fs", item.durationSeconds)) • conf \(String(format: "%.2f", item.transcriptConfidence))")
                                        .font(AppFonts.custom(size: 12))
                                        .foregroundStyle(AppColors.darkTeal)
                                }
                                Spacer()
                                if let id = item.id {
                                    Button(role: .destructive) {
                                        Task { await service.deleteTranscript(id: id) }
                                    } label: {
                                        Image(systemName: "trash")
                                            .foregroundStyle(AppColors.darkTeal)
                                    }
                                    .buttonStyle(.plain)
                                }
                            }
                            .padding(12)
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
            Task { await service.fetchTranscripts() }
        }
        .alert("Delete Everything?", isPresented: $uiState.confirmDeleteAll) {
            Button("Cancel", role: .cancel) {}
            Button("Delete Everything", role: .destructive) {
                Task { await service.deleteEverything() }
            }
        } message: {
            Text("This permanently deletes all transcripts, acoustic features, gaps, and your voice enrolment from the encrypted database.")
        }
    }
}
