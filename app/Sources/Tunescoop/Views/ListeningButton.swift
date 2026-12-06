import SwiftUI

/// Large circular start/stop control. While listening, a ring shows the time left.
struct ListeningButton: View {
    let phase: SessionState
    /// Fraction of the session left, 0...1.
    let remainingFraction: Double
    /// Spoken while listening, e.g. "5 minutes remaining".
    let accessibilityStatus: String
    let enabled: Bool
    let action: () -> Void

    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private let size = Theme.listeningButtonSize
    private let ringWidth: CGFloat = 5
    private let ringGap: CGFloat = 6

    var body: some View {
        Button(action: action) {
            ZStack {
                if phase != .idle {
                    Circle()
                        .stroke(.quaternary, lineWidth: ringWidth)
                    Circle()
                        .trim(from: 0, to: remainingFraction)
                        .stroke(
                            Theme.accent,
                            style: StrokeStyle(lineWidth: ringWidth, lineCap: .round)
                        )
                        .rotationEffect(.degrees(-90))
                        .animation(reduceMotion ? nil : .smooth(duration: 0.25), value: remainingFraction)
                }
                Circle()
                    .fill(Theme.accentGradient)
                    .frame(width: size, height: size)
                    .shadow(color: Theme.violet.opacity(0.18), radius: 12, y: 4)
                    .overlay {
                        if contrast == .increased {
                            Circle().strokeBorder(.primary.opacity(0.6), lineWidth: 1.5)
                        }
                    }
                Image(systemName: phase == .idle ? "play.fill" : "stop.fill")
                    .font(.system(size: 30, weight: .semibold))
                    .foregroundStyle(.white)
                    .contentTransition(.symbolEffect(.replace))
                    // Optical centering for the play triangle.
                    .offset(x: phase == .idle ? 2 : 0)
            }
            .frame(width: size + 2 * (ringGap + ringWidth), height: size + 2 * (ringGap + ringWidth))
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
        .opacity(enabled ? 1 : 0.5)
        .accessibilityLabel(phase == .idle ? "Start listening" : "Stop listening")
        .accessibilityValue(phase == .idle ? "" : accessibilityStatus)
    }
}
