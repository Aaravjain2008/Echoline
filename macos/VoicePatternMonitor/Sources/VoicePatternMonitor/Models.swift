import Foundation

enum ListeningState: String, Codable, Sendable {
    case listening
    case paused
}

enum MonitoringPhase: String, Codable, Sendable {
    case learning
    case monitoring
}

struct AcousticFeatures: Codable, Equatable, Sendable {
    let durationSeconds: Double
    let speakingPaceWpm: Double
    let syllableNucleiPerSec: Double
    let pauseCount: Int
    let pauseFrequencyPerMin: Double
    let meanPauseLengthS: Double
    let medianPauseLengthS: Double
    let pitchVariationSt: Double
    let pitchMedianHz: Double
    let loudnessDbfs: Double
    let noiseFloorDbfs: Double
    let snrDb: Double
    let audioQuality: String

    enum CodingKeys: String, CodingKey {
        case durationSeconds = "duration_seconds"
        case speakingPaceWpm = "speaking_pace_wpm"
        case syllableNucleiPerSec = "syllable_nuclei_per_sec"
        case pauseCount = "pause_count"
        case pauseFrequencyPerMin = "pause_frequency_per_min"
        case meanPauseLengthS = "mean_pause_length_s"
        case medianPauseLengthS = "median_pause_length_s"
        case pitchVariationSt = "pitch_variation_st"
        case pitchMedianHz = "pitch_median_hz"
        case loudnessDbfs = "loudness_dbfs"
        case noiseFloorDbfs = "noise_floor_dbfs"
        case snrDb = "snr_db"
        case audioQuality = "audio_quality"
    }
}

struct UtteranceRecord: Codable, Equatable, Identifiable, Sendable {
    let id: Int?
    let timestamp: String
    let durationSeconds: Double
    let languageMix: String
    let detectedLanguage: String
    let transcriptConfidence: Double
    let transcriptText: String
    let features: AcousticFeatures

    enum CodingKeys: String, CodingKey {
        case id
        case timestamp
        case durationSeconds = "duration_seconds"
        case languageMix = "language_mix"
        case detectedLanguage = "detected_language"
        case transcriptConfidence = "transcript_confidence"
        case transcriptText = "transcript_text"
        case features
    }
}

struct ServiceStatus: Codable, Equatable, Sendable {
    let listeningState: ListeningState
    let phase: MonitoringPhase
    let learningDay: Int
    let learningTotalDays: Int
    let usableSpeechSecondsToday: Double
    let voiceLevel: Double
    let gapCount: Int
    let consentGiven: Bool
    let enrolled: Bool
    let enrolmentSeconds: Double
    let micAvailable: Bool
    let acceptedSegments: Int
    let discardedSegments: Int
    let lastDecision: String?
    let languageMode: String
    let latestUtterance: UtteranceRecord?
    let storedUtteranceCount: Int
    let isDemo: Bool
    let stage: Int

    enum CodingKeys: String, CodingKey {
        case listeningState = "listening_state"
        case phase
        case learningDay = "learning_day"
        case learningTotalDays = "learning_total_days"
        case usableSpeechSecondsToday = "usable_speech_seconds_today"
        case voiceLevel = "voice_level"
        case gapCount = "gap_count"
        case consentGiven = "consent_given"
        case enrolled
        case enrolmentSeconds = "enrolment_seconds"
        case micAvailable = "mic_available"
        case acceptedSegments = "accepted_segments"
        case discardedSegments = "discarded_segments"
        case lastDecision = "last_decision"
        case languageMode = "language_mode"
        case latestUtterance = "latest_utterance"
        case storedUtteranceCount = "stored_utterance_count"
        case isDemo = "is_demo"
        case stage
    }
}

struct FeatureBaseline: Codable, Equatable, Sendable {
    let feature: String
    let median: Double
    let robustSpread: Double
    let sampleDays: Int

    enum CodingKeys: String, CodingKey {
        case feature
        case median
        case robustSpread = "robust_spread"
        case sampleDays = "sample_days"
    }
}

struct BaselineSummary: Codable, Equatable, Sendable {
    let languageMix: String
    let qualifyingDays: Int
    let features: [String: FeatureBaseline]

    enum CodingKeys: String, CodingKey {
        case languageMix = "language_mix"
        case qualifyingDays = "qualifying_days"
        case features
    }
}

struct DailyFeatureSummary: Codable, Equatable, Identifiable, Sendable {
    var id: String { dayDate }
    let dayDate: String
    let languageMix: String
    let usableSeconds: Double
    let utteranceCount: Int
    let medians: [String: Double]
    let meanSnrDb: Double
    let meanLoudnessDbfs: Double

    enum CodingKeys: String, CodingKey {
        case dayDate = "day_date"
        case languageMix = "language_mix"
        case usableSeconds = "usable_seconds"
        case utteranceCount = "utterance_count"
        case medians
        case meanSnrDb = "mean_snr_db"
        case meanLoudnessDbfs = "mean_loudness_dbfs"
    }
}

struct PatternsResponse: Codable, Equatable, Sendable {
    let languageMix: String
    let phase: MonitoringPhase
    let learningDay: Int
    let learningTotalDays: Int
    let learningReason: String?
    let isDemo: Bool
    let baseline: BaselineSummary?
    let dailySummaries: [DailyFeatureSummary]

    enum CodingKeys: String, CodingKey {
        case languageMix = "language_mix"
        case phase
        case learningDay = "learning_day"
        case learningTotalDays = "learning_total_days"
        case learningReason = "learning_reason"
        case isDemo = "is_demo"
        case baseline
        case dailySummaries = "daily_summaries"
    }
}

struct FlagFinding: Codable, Equatable, Identifiable, Sendable {
    var id: String { findingId }
    let findingId: String
    let feature: String
    let featureLabel: String
    let direction: String
    let measuredDescription: String
    let flaggedDays: [String]
    let flaggedDayCount: Int
    let weekMedian: Double
    let baselineMedian: Double
    let robustSpread: Double
    let maxRobustDeviation: Double
    let markedWrong: Bool
    let feedbackReason: String

    enum CodingKeys: String, CodingKey {
        case findingId = "finding_id"
        case feature
        case featureLabel = "feature_label"
        case direction
        case measuredDescription = "measured_description"
        case flaggedDays = "flagged_days"
        case flaggedDayCount = "flagged_day_count"
        case weekMedian = "week_median"
        case baselineMedian = "baseline_median"
        case robustSpread = "robust_spread"
        case maxRobustDeviation = "max_robust_deviation"
        case markedWrong = "marked_wrong"
        case feedbackReason = "feedback_reason"
    }
}

struct WeeklyReport: Codable, Equatable, Identifiable, Sendable {
    var id: String { reportId }
    let reportId: String
    let weekStart: String
    let weekEnd: String
    let languageMix: String
    let phase: MonitoringPhase
    let stillLearning: Bool
    let learningReason: String?
    let isDemo: Bool
    let usableDaysInWindow: Int
    let totalUsableMinutesInWindow: Double
    let gapCountInWindow: Int
    let uncertaintyNote: String
    let disclaimer: String
    let flags: [FlagFinding]
    let comparisonSummary: String
    let templateNarrative: String

    enum CodingKeys: String, CodingKey {
        case reportId = "report_id"
        case weekStart = "week_start"
        case weekEnd = "week_end"
        case languageMix = "language_mix"
        case phase
        case stillLearning = "still_learning"
        case learningReason = "learning_reason"
        case isDemo = "is_demo"
        case usableDaysInWindow = "usable_days_in_window"
        case totalUsableMinutesInWindow = "total_usable_minutes_in_window"
        case gapCountInWindow = "gap_count_in_window"
        case uncertaintyNote = "uncertainty_note"
        case disclaimer
        case flags
        case comparisonSummary = "comparison_summary"
        case templateNarrative = "template_narrative"
    }
}

struct ExplanationResult: Codable, Equatable, Sendable {
    let text: String
    let usedFallback: Bool
    let failures: [String]
    let citedFindingIds: [String]

    enum CodingKeys: String, CodingKey {
        case text
        case usedFallback = "used_fallback"
        case failures
        case citedFindingIds = "cited_finding_ids"
    }
}

struct DailyQualityRow: Codable, Equatable, Identifiable, Sendable {
    var id: String { dayDate }
    let dayDate: String
    let usableMinutes: Double
    let utteranceCount: Int
    let meanConfidence: Double
    let meanNoiseFloorDbfs: Double
    let meanSnrDb: Double
    let audioQuality: String
    let gapCount: Int
    let gapReasons: [String]

    enum CodingKeys: String, CodingKey {
        case dayDate = "day_date"
        case usableMinutes = "usable_minutes"
        case utteranceCount = "utterance_count"
        case meanConfidence = "mean_confidence"
        case meanNoiseFloorDbfs = "mean_noise_floor_dbfs"
        case meanSnrDb = "mean_snr_db"
        case audioQuality = "audio_quality"
        case gapCount = "gap_count"
        case gapReasons = "gap_reasons"
    }
}

struct DailyQualityResponse: Codable, Equatable, Sendable {
    let acceptedSegments: Int
    let discardedSegments: Int
    let days: [DailyQualityRow]

    enum CodingKeys: String, CodingKey {
        case acceptedSegments = "accepted_segments"
        case discardedSegments = "discarded_segments"
        case days
    }
}

struct ReportFeedback: Codable, Equatable, Sendable {
    let reportId: String
    let status: String
    let matchedExperience: String
    let note: String

    enum CodingKeys: String, CodingKey {
        case reportId = "report_id"
        case status
        case matchedExperience = "matched_experience"
        case note
    }
}

struct LocalHealthResponse: Codable, Equatable, Sendable {
    let healthy: Bool
    let listeningUnexpectedlyStopped: Bool
    let freeDiskGb: Double
    let lowStorageWarning: Bool
    let ollamaReachable: Bool
    let deepseek64kReady: Bool
    let hermesInstalled: Bool
    let warnings: [String]

    enum CodingKeys: String, CodingKey {
        case healthy
        case listeningUnexpectedlyStopped = "listening_unexpectedly_stopped"
        case freeDiskGb = "free_disk_gb"
        case lowStorageWarning = "low_storage_warning"
        case ollamaReachable = "ollama_reachable"
        case deepseek64kReady = "deepseek_64k_ready"
        case hermesInstalled = "hermes_installed"
        case warnings
    }
}

struct UserNote: Codable, Equatable, Identifiable, Sendable {
    let id: Int
    let dayDate: String
    let tag: String
    let noteText: String
    let createdAt: String

    enum CodingKeys: String, CodingKey {
        case id
        case dayDate = "day_date"
        case tag
        case noteText = "note_text"
        case createdAt = "created_at"
    }
}

struct EnrolmentResponse: Codable, Sendable {
    let enrolled: Bool
    let enrolmentSeconds: Double
    let message: String

    enum CodingKeys: String, CodingKey {
        case enrolled
        case enrolmentSeconds = "enrolment_seconds"
        case message
    }
}

enum SidebarTab: String, CaseIterable, Identifiable {
    case today = "Today"
    case dataQuality = "Data quality"
    case patterns = "Patterns"
    case weeklyReports = "Weekly reports"
    case journal = "Journal"
    case privacy = "Privacy"

    var id: String { rawValue }

    var iconName: String {
        switch self {
        case .today: return "waveform.path.ecg"
        case .dataQuality: return "checklist"
        case .patterns: return "chart.xyaxis.line"
        case .weeklyReports: return "doc.text"
        case .journal: return "book"
        case .privacy: return "lock.shield"
        }
    }
}

struct EmergencyContact: Codable, Identifiable, Equatable {
    let id: UUID
    var name: String
    var relationship: String
    var phone: String

    init(id: UUID = UUID(), name: String, relationship: String, phone: String) {
        self.id = id
        self.name = name
        self.relationship = relationship
        self.phone = phone
    }
}

struct VerifiedHelpline: Identifiable {
    let id = UUID()
    let region: String
    let name: String
    let number: String
    let notes: String
}

enum FixedHelplines {
    // Fixed static reference list — never generated or modified by any language model.
    static let all: [VerifiedHelpline] = [
        VerifiedHelpline(
            region: "India",
            name: "Tele-MANAS (National Tele Mental Health Programme)",
            number: "14416 or 1-800-891-4416",
            notes: "24/7 toll-free support by the Ministry of Health & Family Welfare."
        ),
        VerifiedHelpline(
            region: "India",
            name: "KIRAN Mental Health Helpline",
            number: "1800-599-0019",
            notes: "24/7 national helpline."
        ),
        VerifiedHelpline(
            region: "United States & Canada",
            name: "988 Suicide & Crisis Lifeline",
            number: "Call or text 988",
            notes: "24/7 free and confidential."
        ),
        VerifiedHelpline(
            region: "United Kingdom",
            name: "NHS 111 / Samaritans",
            number: "111 / 116 123",
            notes: "24/7 support."
        ),
        VerifiedHelpline(
            region: "Emergency",
            name: "Local Emergency Services",
            number: "112 (India/EU) / 911 (US/CA) / 999 (UK)",
            notes: "For immediate physical danger or medical emergencies."
        )
    ]
}
