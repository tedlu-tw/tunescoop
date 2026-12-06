import SwiftUI

/// Colors, spacing, radii, and type used across the popover.
enum Theme {
    // Accent colors from the brief: coral #FF7A8A and violet #8B7BFF.
    static let coral = Color(red: 0xFF / 255, green: 0x7A / 255, blue: 0x8A / 255)
    static let violet = Color(red: 0x8B / 255, green: 0x7B / 255, blue: 0xFF / 255)
    /// Solid accent for the ring, selected chip, waveform, checkmarks, tints.
    static let accent = violet
    /// Soft vertical gradient, used only on the listening button. It starts
    /// 60% of the way from coral to violet (#B97BD0) so the shift is gentle.
    static let accentGradient = LinearGradient(
        colors: [Color(red: 0xB9 / 255, green: 0x7B / 255, blue: 0xD0 / 255), violet],
        startPoint: .top,
        endPoint: .bottom
    )

    enum Spacing {
        static let xs: CGFloat = 4
        static let s: CGFloat = 8
        static let m: CGFloat = 12
        static let l: CGFloat = 16
        static let xl: CGFloat = 20
    }

    enum Radius {
        static let card: CGFloat = 14
        static let chip: CGFloat = 10
        static let artwork: CGFloat = 8
    }

    static let popoverWidth: CGFloat = 340
    static let contentPadding: CGFloat = 16
    static let listeningButtonSize: CGFloat = 88
}

/// Material card with a continuous corner radius; adds a border under Increase Contrast.
struct CardBackground: ViewModifier {
    @Environment(\.colorSchemeContrast) private var contrast
    var radius: CGFloat = Theme.Radius.card

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background(.regularMaterial, in: shape)
            .overlay {
                if contrast == .increased {
                    shape.strokeBorder(.primary.opacity(0.5), lineWidth: 1)
                }
            }
    }
}

extension View {
    func card(radius: CGFloat = Theme.Radius.card) -> some View {
        modifier(CardBackground(radius: radius))
    }
}

/// "mm:ss", or "h:mm:ss" from one hour up.
func clockText(_ seconds: Int) -> String {
    let s = max(0, seconds)
    let h = s / 3600
    let m = (s % 3600) / 60
    let sec = s % 60
    return h > 0
        ? String(format: "%d:%02d:%02d", h, m, sec)
        : String(format: "%02d:%02d", m, sec)
}

/// Spoken form for VoiceOver, e.g. "1 hour 5 minutes remaining".
func spokenDuration(_ seconds: Int) -> String {
    let formatter = DateComponentsFormatter()
    formatter.unitsStyle = .full
    formatter.allowedUnits = seconds >= 3600 ? [.hour, .minute] : [.minute, .second]
    return formatter.string(from: TimeInterval(max(0, seconds))) ?? "\(seconds) seconds"
}
