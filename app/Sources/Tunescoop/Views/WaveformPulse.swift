import SwiftUI

/// Decorative five-bar waveform shown while listening. It does not follow the
/// real audio level. It stops animating when `isActive` is false (popover
/// closed) and is static under Reduce Motion.
struct WaveformPulse: View {
    let isActive: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private let barCount = 5
    private let height: CGFloat = 22
    private let restingLevels: [Double] = [0.45, 0.75, 1.0, 0.7, 0.5]

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: !isActive || reduceMotion)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            HStack(spacing: 4) {
                ForEach(0..<barCount, id: \.self) { index in
                    Capsule(style: .continuous)
                        .fill(Theme.accent)
                        .frame(width: 4, height: height * level(index, t))
                }
            }
            .frame(height: height)
        }
        .frame(maxWidth: .infinity)
        .accessibilityHidden(true)
    }

    private func level(_ index: Int, _ t: TimeInterval) -> Double {
        if reduceMotion || !isActive { return restingLevels[index] }
        // Calm: about one cycle every 1.4 s, each bar offset in phase.
        let phase = Double(index) * 0.9
        let wave = 0.5 + 0.5 * sin(t * 2 * .pi / 1.4 + phase)
        return 0.3 + 0.7 * wave
    }
}
