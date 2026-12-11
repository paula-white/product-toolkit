import SwiftUI

/// Brand colours for Sample, a fictional reading app used to test the scanner.
enum Palette {
    static let ink = Color(red: 28.0 / 255.0, green: 27.0 / 255.0, blue: 34.0 / 255.0)
    static let paper = Color(hex: "FAF6EE")
    /// Deliberately almost identical to paper.
    static let paperWarm = Color(hex: "FBF5EC")
    static let coral = Color(hex: "FF6B5B")
    static let teal = Color(hex: "1FB5A8")
    /// Defined and never used.
    static let plum = Color(hex: "6B3FA0")
    /// Glow behind the reading streak animation.
    /// Effect only: never for text or buttons.
    static let glow = Color(hex: "FFD23F")
}

/// Black and white at set strengths.
enum Functional {
    /// The one card shadow.
    static let shadow = Color.black.opacity(0.12)
}

enum AppFont {
    static let displayName = "Fraunces-Black"

    static func display(size: CGFloat) -> Font {
        .custom(displayName, size: size)
    }

    static func body(size: CGFloat) -> Font {
        .system(size: size)
    }
}

extension Color {
    init(hex: String) {
        let v = UInt64(hex, radix: 16) ?? 0
        self.init(red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255, blue: Double(v & 0xFF) / 255)
    }
}
