import AppKit
import SwiftUI

/// Steps for signing in with a Spotify app the person created themselves,
/// and a field for its client ID.
struct SpotifyAppSetup: View {
    let model: SessionViewModel
    @State private var clientID: String
    @State private var copied = false

    init(model: SessionViewModel) {
        self.model = model
        _clientID = State(initialValue: model.ownClientID ?? "")
    }

    private var validID: String? { SpotifyAppSettings.normalized(clientID) }
    private var showsFormatHint: Bool {
        !clientID.trimmingCharacters(in: .whitespaces).isEmpty && validID == nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            Text("Use your own Spotify app")
                .font(.headline)
            if model.spotifyAppMissing {
                Text("This copy of Tunescoop has no Spotify app set up. Create one to sign in.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            step(1) {
                Text("Create an app in the Spotify developer dashboard. The account needs Spotify Premium.")
                Link("Open the dashboard", destination: SpotifyAppSettings.dashboardURL)
            }
            step(2) {
                Text("Under Redirect URIs, add:")
                HStack(spacing: Theme.Spacing.s) {
                    Text(SpotifyAppSettings.redirectURI)
                        .font(.caption.monospaced())
                        .textSelection(.enabled)
                        .lineLimit(1)
                    Spacer(minLength: 0)
                    Button(copied ? "Copied" : "Copy", action: copyRedirectURI)
                        .controlSize(.small)
                }
            }
            step(3) {
                Text("Under APIs used, select Web API, then save.")
            }
            step(4) {
                Text("Copy the app's Client ID and paste it here.")
                HStack(spacing: Theme.Spacing.s) {
                    TextField("Client ID", text: $clientID)
                        .textFieldStyle(.roundedBorder)
                        .font(.caption.monospaced())
                        .onSubmit(save)
                    Button("Paste", action: paste)
                        .controlSize(.small)
                }
                if showsFormatHint {
                    Text("A Client ID is 32 characters, using 0–9 and a–f.")
                        .font(.caption)
                        .foregroundStyle(.orange)
                }
            }

            HStack(spacing: Theme.Spacing.s) {
                if model.spotifyAppMissing {
                    Button("Listen without Spotify", action: model.useListOnly)
                        .buttonStyle(.borderless)
                        .controlSize(.small)
                }
                if model.ownClientID != nil {
                    Button("Use Tunescoop's App", action: model.useBuiltInSpotifyApp)
                        .buttonStyle(.borderless)
                        .controlSize(.small)
                }
                Spacer()
                if !model.spotifyAppMissing {
                    Button("Cancel") { model.showsSpotifyAppSetup = false }
                }
                Button("Use This App", action: save)
                    .buttonStyle(.borderedProminent)
                    .tint(Theme.accent)
                    .disabled(validID == nil || model.phase != .idle)
            }
        }
    }

    private func step(_ number: Int, @ViewBuilder content: () -> some View) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.s) {
            Text("\(number).")
                .font(.callout.monospacedDigit())
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                content()
            }
            .font(.callout)
            .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func copyRedirectURI() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(SpotifyAppSettings.redirectURI, forType: .string)
        copied = true
    }

    // A button as well as Command-V: menu bar apps have no Edit menu.
    private func paste() {
        if let text = NSPasteboard.general.string(forType: .string) {
            clientID = text.trimmingCharacters(in: .whitespacesAndNewlines)
        }
    }

    private func save() {
        guard let validID else { return }
        model.useOwnSpotifyApp(clientID: validID)
    }
}
