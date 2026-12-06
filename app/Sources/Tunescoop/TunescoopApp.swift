import AppKit
import SwiftUI

@main
struct TunescoopApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        MenuBarExtra {
            PopoverView(model: appDelegate.model)
        } label: {
            MenuBarLabel(model: appDelegate.model)
        }
        .menuBarExtraStyle(.window)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let model = SessionViewModel()

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Menu bar only: no Dock icon, no main window.
        NSApp.setActivationPolicy(.accessory)
    }

    func applicationWillTerminate(_ notification: Notification) {
        model.shutdownEngine()
    }
}

/// The menu bar icon: a waveform, animated while listening, with the number
/// of songs added this session.
struct MenuBarLabel: View {
    let model: SessionViewModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 3) {
            Image(systemName: "waveform")
                .symbolEffect(
                    .variableColor.iterative,
                    options: .repeating,
                    isActive: model.isListening && !reduceMotion
                )
                .foregroundStyle(model.isListening ? AnyShapeStyle(Theme.accent) : AnyShapeStyle(.primary))
            if model.addedCount > 0 {
                Text("\(model.addedCount)")
                    .monospacedDigit()
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Tunescoop")
        .accessibilityValue(
            model.isListening
                ? "Listening, \(model.addedCount) songs \(model.sessionIsListOnly ? "found" : "added")"
                : "Idle"
        )
    }
}
