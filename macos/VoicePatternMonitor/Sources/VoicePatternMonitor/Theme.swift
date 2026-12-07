import AppKit
import CoreText
import SwiftUI

enum AppColors {
    static let background = Color(hex: 0xFAFAFA)
    static let mint = Color(hex: 0xBBDDD1)
    static let tealAccent = Color(hex: 0x4A9F93)
    static let darkTeal = Color(hex: 0x2F6B75)
    static let deepSlate = Color(hex: 0x14363B)
}

extension Color {
    init(hex: UInt32, opacity: Double = 1.0) {
        let r = Double((hex >> 16) & 0xFF) / 255.0
        let g = Double((hex >> 8) & 0xFF) / 255.0
        let b = Double(hex & 0xFF) / 255.0
        self.init(.sRGB, red: r, green: g, blue: b, opacity: opacity)
    }
}

@MainActor
enum AppFonts {
    private static var didRegister = false
    private(set) static var activeFamily: String = "Figtree"

    static func registerIfNeeded() {
        guard !didRegister else { return }
        didRegister = true

        // Use Proxima Nova only if a licensed copy is already installed on the Mac.
        if NSFont(name: "ProximaNova-Regular", size: 14) != nil {
            activeFamily = "Proxima Nova"
            return
        }

        if let url = Bundle.module.url(forResource: "Figtree", withExtension: "ttf", subdirectory: "Fonts")
            ?? Bundle.module.url(forResource: "Figtree", withExtension: "ttf")
        {
            CTFontManagerRegisterFontsForURL(url as CFURL, .process, nil)
            activeFamily = "Figtree"
        } else {
            activeFamily = ".AppleSystemUIFont"
        }
    }

    static func custom(size: CGFloat, weight: Font.Weight = .regular) -> Font {
        registerIfNeeded()
        if activeFamily == ".AppleSystemUIFont" {
            return .system(size: size, weight: weight)
        }
        return .custom(activeFamily, size: size).weight(weight)
    }
}
