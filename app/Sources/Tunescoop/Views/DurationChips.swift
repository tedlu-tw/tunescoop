import SwiftUI

/// Single-select session length: 30 min, 1 hr, 2 hr, no limit, or a custom
/// number of minutes.
struct DurationChips: View {
    @Binding var selection: DurationChoice
    @Binding var customMinutes: Int
    let enabled: Bool

    @Environment(\.colorSchemeContrast) private var contrast

    var body: some View {
        VStack(spacing: Theme.Spacing.s) {
            HStack(spacing: 6) {
                ForEach(DurationChoice.presets, id: \.self) { choice in
                    chip(choice)
                }
            }
            if selection == .custom {
                Stepper(value: $customMinutes, in: 5...480, step: 5) {
                    Text("\(customMinutes) min")
                        .monospacedDigit()
                        .fontDesign(.rounded)
                }
                .accessibilityLabel("Custom length")
                .accessibilityValue("\(customMinutes) minutes")
            }
        }
        .disabled(!enabled)
        .opacity(enabled ? 1 : 0.5)
    }

    private func chip(_ choice: DurationChoice) -> some View {
        let selected = selection == choice
        let shape = Capsule(style: .continuous)
        return Button {
            selection = choice
        } label: {
            Group {
                if choice == .unlimited {
                    Image(systemName: "infinity")
                        .fontWeight(selected ? .semibold : .regular)
                } else {
                    Text(choice.label(customMinutes: customMinutes, selected: selected))
                        .fontWeight(selected ? .semibold : .regular)
                }
            }
                .font(.callout)
                .fontDesign(.rounded)
                .lineLimit(1)
                .fixedSize()
                .padding(.horizontal, Theme.Spacing.s)
                .padding(.vertical, 5)
                .foregroundStyle(selected ? AnyShapeStyle(.white) : AnyShapeStyle(.primary))
                .background {
                    if selected {
                        shape.fill(Theme.accent)
                    } else {
                        shape.fill(.quaternary)
                    }
                }
                .overlay {
                    if contrast == .increased {
                        shape.strokeBorder(.primary.opacity(0.5), lineWidth: 1)
                    }
                }
                .contentShape(shape)
        }
        .buttonStyle(.plain)
        .help(choice == .unlimited ? "No time limit: listen until you stop" : "")
        .accessibilityLabel(
            choice == .custom
                ? "Custom length"
                : choice.label(customMinutes: customMinutes, selected: selected)
        )
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}
