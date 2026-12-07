import AppKit
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let service = LocalServiceClient()
    let uiState = MainUIState()
    let helpModel = HelpViewModel()
    private var statusItem: NSStatusItem?
    private var mainWindow: NSWindow?
    private var statusMenu: NSMenu?
    private var toggleMenuItem: NSMenuItem?
    private var statusHeaderItem: NSMenuItem?
    var isWindowHidden: Bool = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        AppFonts.registerIfNeeded()
        NSApp.setActivationPolicy(.regular)

        setupMenuBar()
        service.onStatusChange = { [weak self] status in
            self?.updateMenuBar(for: status)
        }
        service.start()
        updateMenuBar(for: service.status)

        let wsCenter = NSWorkspace.shared.notificationCenter
        wsCenter.addObserver(forName: NSWorkspace.willSleepNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in await self?.service.notifySleep() }
        }
        wsCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in await self?.service.notifyWake() }
        }

        DispatchQueue.main.async { [weak self] in
            self?.attachWindowDelegate()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // Keep running in the menu bar when the window is closed or minimized
        return false
    }

    func applicationWillTerminate(_ notification: Notification) {
        service.stop()
    }

    private func attachWindowDelegate() {
        if let window = NSApp.windows.first {
            mainWindow = window
            window.delegate = self
            window.title = "Voice Pattern Monitor"
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        // Closing the window hides it to the menu bar instead of quitting
        sender.orderOut(nil)
        isWindowHidden = true
        return false
    }

    func windowDidMiniaturize(_ notification: Notification) {
        isWindowHidden = true
    }

    func windowDidDeminiaturize(_ notification: Notification) {
        isWindowHidden = false
    }

    private func setupMenuBar() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = item

        if let button = item.button {
            button.target = self
            button.action = #selector(statusBarClicked(_:))
            button.sendAction(on: [.leftMouseUp, .rightMouseUp])
            button.toolTip = "Left-click: Pause/Resume • Right-click: Menu"
        }

        let menu = NSMenu()
        let header = NSMenuItem(title: "Listening — Learning day 1 of 14", action: nil, keyEquivalent: "")
        header.isEnabled = false
        statusHeaderItem = header
        menu.addItem(header)
        menu.addItem(.separator())

        let toggleItem = NSMenuItem(title: "Pause Listening", action: #selector(menuTogglePause), keyEquivalent: "p")
        toggleItem.target = self
        toggleMenuItem = toggleItem
        menu.addItem(toggleItem)

        let openItem = NSMenuItem(title: "Open Window", action: #selector(openMainWindow), keyEquivalent: "o")
        openItem.target = self
        menu.addItem(openItem)

        menu.addItem(.separator())

        let quitItem = NSMenuItem(title: "Quit Voice Pattern Monitor", action: #selector(quitApp), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)

        statusMenu = menu
    }

    private func updateMenuBar(for status: ServiceStatus) {
        let isPaused = status.listeningState == .paused
        if let button = statusItem?.button {
            let symbolName = isPaused ? "pause.circle" : "waveform.circle.fill"
            button.image = NSImage(systemSymbolName: symbolName, accessibilityDescription: isPaused ? "Paused" : "Listening")
            button.title = isPaused ? " Paused" : " Listening"
            button.imagePosition = .imageLeading
        }

        let phaseText = status.phase == .learning
            ? "Learning day \(status.learningDay) of \(status.learningTotalDays)"
            : "Monitoring"
        statusHeaderItem?.title = "\(isPaused ? "Paused" : "Listening") — \(phaseText)"
        toggleMenuItem?.title = isPaused ? "Resume Listening" : "Pause Listening"
    }

    @objc private func statusBarClicked(_ sender: NSStatusBarButton) {
        guard let event = NSApp.currentEvent else {
            Task { await service.togglePause() }
            return
        }
        if event.type == .rightMouseUp || event.modifierFlags.contains(.control) {
            if let menu = statusMenu, let button = statusItem?.button {
                statusItem?.menu = menu
                button.performClick(nil)
                statusItem?.menu = nil
            }
        } else {
            // One click pauses/resumes
            Task { await service.togglePause() }
        }
    }

    @objc private func menuTogglePause() {
        Task { await service.togglePause() }
    }

    @objc private func openMainWindow() {
        NSApp.activate(ignoringOtherApps: true)
        if let window = mainWindow ?? NSApp.windows.first {
            mainWindow = window
            window.delegate = self
            window.deminiaturize(nil)
            window.makeKeyAndOrderFront(nil)
            isWindowHidden = false
        }
    }

    @objc private func quitApp() {
        service.stop()
        NSApp.terminate(nil)
    }
}
