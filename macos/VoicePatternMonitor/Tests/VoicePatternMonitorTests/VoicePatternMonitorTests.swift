import Foundation
import Testing
@testable import VoicePatternMonitor

@Suite("VoicePatternMonitor Stage 1 Tests")
struct VoicePatternMonitorTests {
    @Test("ServiceStatus JSON decoding")
    func serviceStatusDecoding() throws {
        let json = """
        {
            "listening_state": "listening",
            "phase": "learning",
            "learning_day": 3,
            "learning_total_days": 14,
            "usable_speech_seconds_today": 125.5,
            "voice_level": 0.42,
            "gap_count": 1,
            "stage": 1
        }
        """.data(using: .utf8)!

        let status = try JSONDecoder().decode(ServiceStatus.self, from: json)
        #expect(status.listeningState == .listening)
        #expect(status.phase == .learning)
        #expect(status.learningDay == 3)
        #expect(status.learningTotalDays == 14)
        #expect(status.gapCount == 1)
    }

    @Test("Fixed helplines are non-empty")
    func fixedHelplinesNonEmpty() {
        #expect(!FixedHelplines.all.isEmpty)
    }
}
