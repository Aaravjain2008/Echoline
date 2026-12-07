// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "VoicePatternMonitor",
    platforms: [
        .macOS(.v14)
    ],
    products: [
        .executable(name: "VoicePatternMonitor", targets: ["VoicePatternMonitor"])
    ],
    targets: [
        .executableTarget(
            name: "VoicePatternMonitor",
            resources: [
                .process("Resources")
            ]
        ),
        .testTarget(
            name: "VoicePatternMonitorTests",
            dependencies: ["VoicePatternMonitor"]
        )
    ]
)
