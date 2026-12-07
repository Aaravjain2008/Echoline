import Foundation
import Security

@MainActor
@Observable
final class LocalServiceClient {
    var status: ServiceStatus = ServiceStatus(
        listeningState: .listening,
        phase: .learning,
        learningDay: 1,
        learningTotalDays: 14,
        usableSpeechSecondsToday: 0,
        voiceLevel: 0,
        gapCount: 0,
        consentGiven: false,
        enrolled: false,
        enrolmentSeconds: 0,
        micAvailable: true,
        acceptedSegments: 0,
        discardedSegments: 0,
        lastDecision: nil,
        languageMode: "en",
        latestUtterance: nil,
        storedUtteranceCount: 0,
        isDemo: false,
        stage: 7
    )
    var transcripts: [UtteranceRecord] = []
    var patterns: PatternsResponse?
    var weeklyReports: [WeeklyReport] = []
    var explanationsByReportId: [String: ExplanationResult] = [:]
    var explainingReportId: String?
    var dailyQuality: DailyQualityResponse?
    var reportFeedback: [String: ReportFeedback] = [:]
    var localHealth: LocalHealthResponse?
    var userNotes: [UserNote] = []
    var isConnected: Bool = false
    var isEnrolling: Bool = false
    var enrolmentMessage: String?
    var lastError: String?

    private let baseURL: URL
    private let token: String
    private var backendProcess: Process?
    private var pollTask: Task<Void, Never>?

    var onStatusChange: ((ServiceStatus) -> Void)?

    init(port: Int = 8765) {
        self.baseURL = URL(string: "http://127.0.0.1:\(port)")!
        if let envToken = ProcessInfo.processInfo.environment["VPM_API_TOKEN"], !envToken.isEmpty {
            self.token = envToken
        } else {
            self.token = Self.generateToken()
        }
    }

    private static func generateToken() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        _ = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        return Data(bytes).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    func start() {
        launchBackendIfNeeded()
        startPolling()
    }

    func stop() {
        pollTask?.cancel()
        pollTask = nil
        if let proc = backendProcess, proc.isRunning {
            proc.terminate()
        }
        backendProcess = nil
    }

    private func launchBackendIfNeeded() {
        // Locate backend directory relative to workspace or app bundle
        let fm = FileManager.default
        let candidates = [
            fm.currentDirectoryPath + "/backend",
            Bundle.main.bundleURL.deletingLastPathComponent().appendingPathComponent("backend").path,
            "/Users/aaravjain/Desktop/ai monitoring /backend"
        ]
        guard let backendDir = candidates.first(where: { fm.fileExists(atPath: $0 + "/app/main.py") }) else {
            lastError = "Local service directory not found; running UI in standalone preview."
            return
        }

        let venvPython = backendDir + "/.venv/bin/python"
        guard fm.fileExists(atPath: venvPython) else {
            lastError = "Python venv not found at \(venvPython)."
            return
        }

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: venvPython)
        proc.arguments = ["-m", "app.main"]
        proc.currentDirectoryURL = URL(fileURLWithPath: backendDir)
        var env = ProcessInfo.processInfo.environment
        env["VPM_API_TOKEN"] = token
        env["VPM_PORT"] = String(baseURL.port ?? 8765)
        env["VPM_ENABLE_AUDIO"] = "1"
        env["VPM_DB_KEY"] = KeychainHelper.getOrCreateDatabaseHexKey()
        if let appSupport = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first {
            let stateDir = appSupport.appendingPathComponent("VoicePatternMonitor", isDirectory: true)
            env["VPM_STATE_DIR"] = stateDir.path
        }
        proc.environment = env
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = FileHandle.nullDevice

        do {
            try proc.run()
            backendProcess = proc
        } catch {
            lastError = "Failed to start local service: \(error.localizedDescription)"
        }
    }

    private func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            // Brief startup grace for uvicorn
            try? await Task.sleep(for: .milliseconds(450))
            while !Task.isCancelled {
                await self?.fetchStatus()
                try? await Task.sleep(for: .milliseconds(250))
            }
        }
    }

    func fetchStatus() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/status"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 1.5

        do {
            let (data, response) = try await URLSession.shared.data(for: req)
            guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                isConnected = false
                return
            }
            let decoded = try JSONDecoder().decode(ServiceStatus.self, from: data)
            status = decoded
            isConnected = true
            lastError = nil
            onStatusChange?(decoded)
        } catch {
            isConnected = false
        }
    }

    func togglePause() async {
        let endpoint = status.listeningState == .listening ? "v1/control/pause" : "v1/control/resume"
        var req = URLRequest(url: baseURL.appendingPathComponent(endpoint))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 2.0

        do {
            let (data, response) = try await URLSession.shared.data(for: req)
            if let http = response as? HTTPURLResponse, http.statusCode == 200 {
                let decoded = try JSONDecoder().decode(ServiceStatus.self, from: data)
                status = decoded
                isConnected = true
                onStatusChange?(decoded)
                return
            }
        } catch {
            // Fall back to local toggle if backend is not reachable
        }

        // Local fallback state update so UI/menu bar remains responsive
        let nextState: ListeningState = status.listeningState == .listening ? .paused : .listening
        status = ServiceStatus(
            listeningState: nextState,
            phase: status.phase,
            learningDay: status.learningDay,
            learningTotalDays: status.learningTotalDays,
            usableSpeechSecondsToday: status.usableSpeechSecondsToday,
            voiceLevel: nextState == .paused ? 0.0 : status.voiceLevel,
            gapCount: nextState == .paused ? status.gapCount + 1 : status.gapCount,
            consentGiven: status.consentGiven,
            enrolled: status.enrolled,
            enrolmentSeconds: status.enrolmentSeconds,
            micAvailable: status.micAvailable,
            acceptedSegments: status.acceptedSegments,
            discardedSegments: status.discardedSegments,
            lastDecision: status.lastDecision,
            languageMode: status.languageMode,
            latestUtterance: status.latestUtterance,
            storedUtteranceCount: status.storedUtteranceCount,
            isDemo: status.isDemo,
            stage: status.stage
        )
        onStatusChange?(status)
    }

    func grantConsent() async {
        await postStatusUpdate(path: "v1/consent")
    }

    func recordEnrolment() async {
        isEnrolling = true
        enrolmentMessage = "Listening for 5 seconds — please speak naturally..."
        defer { isEnrolling = false }

        var req = URLRequest(url: baseURL.appendingPathComponent("v1/enrolment/record"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 12.0

        do {
            let (data, response) = try await URLSession.shared.data(for: req)
            if let http = response as? HTTPURLResponse, http.statusCode == 200 {
                let res = try JSONDecoder().decode(EnrolmentResponse.self, from: data)
                enrolmentMessage = res.message
                await fetchStatus()
            } else {
                enrolmentMessage = "Could not detect enough clear speech. Please try again."
            }
        } catch {
            enrolmentMessage = "Enrolment error: \(error.localizedDescription)"
        }
    }

    func notifySleep() async {
        await postStatusUpdate(path: "v1/gaps/sleep")
    }

    func notifyWake() async {
        await postStatusUpdate(path: "v1/gaps/wake")
    }

    func setLanguageMode(_ mode: String) async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/config/language"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["language_mode": mode])
        req.timeoutInterval = 2.0

        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode(ServiceStatus.self, from: data)
        {
            status = decoded
            isConnected = true
            onStatusChange?(decoded)
        }
    }

    func fetchTranscripts() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/privacy/transcripts"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 3.0

        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode([UtteranceRecord].self, from: data)
        {
            transcripts = decoded
        }
    }

    func exportTranscriptsData() async -> Data? {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/privacy/export"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 5.0

        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200
        {
            return data
        }
        return nil
    }

    func deleteTranscript(id: Int) async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/privacy/transcripts/\(id)"))
        req.httpMethod = "DELETE"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 3.0

        _ = try? await URLSession.shared.data(for: req)
        await fetchTranscripts()
        await fetchStatus()
    }

    func deleteEverything() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/privacy/everything"))
        req.httpMethod = "DELETE"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 5.0

        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode(ServiceStatus.self, from: data)
        {
            status = decoded
            transcripts = []
            patterns = nil
            weeklyReports = []
            userNotes = []
            onStatusChange?(decoded)
        }
    }

    func fetchPatterns(languageMix: String = "en") async {
        var comps = URLComponents(url: baseURL.appendingPathComponent("v1/patterns"), resolvingAgainstBaseURL: false)!
        comps.queryItems = [URLQueryItem(name: "language_mix", value: languageMix)]
        var req = URLRequest(url: comps.url!)
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 3.0

        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode(PatternsResponse.self, from: data)
        {
            patterns = decoded
        }
    }

    func fetchWeeklyReports() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/reports/weekly"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 3.0

        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode([WeeklyReport].self, from: data)
        {
            weeklyReports = decoded
        }
    }

    func generateWeeklyReport(languageMix: String = "en") async {
        var comps = URLComponents(url: baseURL.appendingPathComponent("v1/reports/weekly/generate"), resolvingAgainstBaseURL: false)!
        comps.queryItems = [URLQueryItem(name: "language_mix", value: languageMix)]
        var req = URLRequest(url: comps.url!)
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 5.0
        _ = try? await URLSession.shared.data(for: req)
        await fetchWeeklyReports()
        await fetchPatterns(languageMix: languageMix)
    }

    func exportWeeklyReportPDF(reportId: String) async -> Data? {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/reports/weekly/\(reportId)/pdf"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 5.0
        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200
        {
            return data
        }
        return nil
    }

    func explainWeeklyReport(reportId: String) async {
        explainingReportId = reportId
        defer { explainingReportId = nil }

        var req = URLRequest(url: baseURL.appendingPathComponent("v1/reports/weekly/\(reportId)/explain"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 130.0
        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode(ExplanationResult.self, from: data)
        {
            explanationsByReportId[reportId] = decoded
        }
    }

    func fetchNotes() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/notes"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 3.0
        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode([UserNote].self, from: data)
        {
            userNotes = decoded
        }
    }

    func addNote(dayDate: String, tag: String, text: String) async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/notes"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: [
            "day_date": dayDate,
            "tag": tag,
            "note_text": text
        ])
        req.timeoutInterval = 3.0
        _ = try? await URLSession.shared.data(for: req)
        await fetchNotes()
    }

    func markFlagWrong(findingId: String, markedWrong: Bool, reason: String) async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/flags/\(findingId)/feedback"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: [
            "marked_wrong": markedWrong,
            "reason": reason
        ])
        req.timeoutInterval = 4.0
        _ = try? await URLSession.shared.data(for: req)
        await fetchWeeklyReports()
    }

    func simulateDemoWeeks() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/demo/simulate"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 10.0
        _ = try? await URLSession.shared.data(for: req)
        await fetchStatus()
        await fetchPatterns()
        await fetchWeeklyReports()
        await fetchNotes()
    }

    func clearDemo() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/demo/clear"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 5.0
        _ = try? await URLSession.shared.data(for: req)
        await fetchStatus()
        patterns = nil
        weeklyReports = []
        userNotes = []
        dailyQuality = nil
        reportFeedback = [:]
    }

    func fetchDailyQuality() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/quality/daily"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 3.0
        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode(DailyQualityResponse.self, from: data)
        {
            dailyQuality = decoded
        }
    }

    func fetchLocalHealth() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/health/local"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 3.0
        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode(LocalHealthResponse.self, from: data)
        {
            localHealth = decoded
        }
    }

    func fetchReportFeedback() async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/reports/weekly/feedback"))
        req.httpMethod = "GET"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 3.0
        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode([String: ReportFeedback].self, from: data)
        {
            reportFeedback = decoded
        }
    }

    func submitReportFeedback(reportId: String, status: String, matchedExperience: String, note: String = "") async {
        var req = URLRequest(url: baseURL.appendingPathComponent("v1/reports/weekly/\(reportId)/feedback"))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: [
            "status": status,
            "matched_experience": matchedExperience,
            "note": note
        ])
        req.timeoutInterval = 3.0
        _ = try? await URLSession.shared.data(for: req)
        await fetchReportFeedback()
    }

    private func postStatusUpdate(path: String) async {
        var req = URLRequest(url: baseURL.appendingPathComponent(path))
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 2.0

        if let (data, response) = try? await URLSession.shared.data(for: req),
           let http = response as? HTTPURLResponse, http.statusCode == 200,
           let decoded = try? JSONDecoder().decode(ServiceStatus.self, from: data)
        {
            status = decoded
            isConnected = true
            onStatusChange?(decoded)
        }
    }
}
