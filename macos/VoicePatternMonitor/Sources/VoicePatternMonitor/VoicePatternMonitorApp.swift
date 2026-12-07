import SwiftUI

@main
struct VoicePatternMonitorApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup {
            ContentView(
                service: appDelegate.service,
                uiState: appDelegate.uiState,
                helpModel: appDelegate.helpModel,
                isWindowHidden: appDelegate.isWindowHidden
            )
        }
        .windowStyle(.titleBar)
    }
}
