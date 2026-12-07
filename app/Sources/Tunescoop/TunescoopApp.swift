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

/// The menu bar icon: a waveform, inside a filled circle while a session is
/// running, with the number of songs in the list.
///
/// The menu bar draws the label in one color (a template image), so the
/// state is shown by the symbol's shape, not by color.
struct MenuBarLabel: View {
    let model: SessionViewModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var isRunning: Bool { model.phase != .idle }

    var body: some View {
        HStack(spacing: 3) {
            Image(systemName: isRunning ? "waveform.circle.fill" : "waveform")
                .symbolEffect(
                    .variableColor.iterative,
                    options: .repeating,
                    isActive: model.isListening && !reduceMotion
                )
            if model.addedCount > 0 {
                Text("\(model.addedCount)")
                    .monospacedDigit()
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Tunescoop")
        .accessibilityValue(accessibilityValue)
    }

    private var accessibilityValue: String {
        let songs = "\(model.addedCount) songs \(model.sessionIsListOnly ? "found" : "added")"
        switch model.phase {
        case .listening: return "Listening, \(songs)"
        case .stopping: return "Stopping, \(songs)"
        case .idle: return "Idle"
        }
    }
}
