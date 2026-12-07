import AppKit
import SwiftUI

struct PopoverView: View {
    @Bindable var model: SessionViewModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var stateAnimation: Animation {
        reduceMotion ? .easeInOut(duration: 0.2) : .smooth(duration: 0.25)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            HeaderRow(model: model)

            if let update = model.availableUpdate {
                UpdateNotice(update: update, model: model)
                    .transition(.opacity)
            }

            if model.loginItemStatus == .needsApproval {
                LoginApprovalNote(model: model)
                    .transition(.opacity)
            }

            ForEach(model.banners) { banner in
                BannerView(banner: banner, model: model)
                    .transition(.opacity)
            }

            switch model.auth {
            case .unknown:
                ConnectingCard(engineStatus: model.engineStatus)
            case .signedOut, .signingIn:
                if model.isListOnlyMode && !model.showsSpotifyAppSetup {
                    SessionViews(model: model) {
                        ListOnlyNote(model: model)
                    }
                } else {
                    SignInCard(model: model)
                }
            case .signedIn:
                SessionViews(model: model) {
                    PlaylistPicker(
                        playlists: model.playlists,
                        selectedID: $model.selectedPlaylistID,
                        enabled: model.phase == .idle,
                        onRefresh: model.refreshPlaylists
                    )
                }
            }
        }
        .padding(Theme.contentPadding)
        .frame(width: Theme.popoverWidth)
        .animation(stateAnimation, value: model.phase)
        .animation(stateAnimation, value: model.auth)
        .animation(stateAnimation, value: model.banners)
        .animation(stateAnimation, value: model.summary)
        .animation(stateAnimation, value: model.showsSpotifyAppSetup)
        .animation(stateAnimation, value: model.isListOnlyMode)
        .animation(stateAnimation, value: model.showsSilenceHint)
        .animation(stateAnimation, value: model.availableUpdate)
        .animation(stateAnimation, value: model.loginItemStatus)
        .background(WindowVisibilityTracker { model.isPopoverVisible = $0 })
    }
}

/// The controls and song list, with `destination` (the playlist picker, or
/// the list-only note) under the listening button.
private struct SessionViews<Destination: View>: View {
    let model: SessionViewModel
    @ViewBuilder let destination: Destination

    var body: some View {
        ControlCard(model: model)
        destination
        if model.phase != .idle {
            WaveformPulse(isActive: model.isPopoverVisible && model.isListening)
                .padding(.vertical, Theme.Spacing.xs)
                .transition(.opacity)
            if model.showsSilenceHint {
                SilenceHint(model: model)
                    .transition(.opacity)
            }
        } else if let summary = model.summary {
            SummaryRow(summary: summary, listOnly: model.sessionIsListOnly, onDone: model.dismissSummary)
                .transition(.opacity)
        }
        ScoopsSection(model: model)
    }
}

/// Shown in place of the playlist picker when listening without Spotify.
private struct ListOnlyNote: View {
    let model: SessionViewModel

    var body: some View {
        HStack(spacing: Theme.Spacing.s) {
            Image(systemName: "list.bullet")
                .foregroundStyle(.secondary)
            Text("Songs are listed here, not added to Spotify.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button("Sign In", action: model.signInFromListOnly)
                .controlSize(.small)
                .disabled(model.phase != .idle)
        }
    }
}

/// Shown while the Mac's audio stays silent.
private struct SilenceHint: View {
    let model: SessionViewModel

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.s) {
            Image(systemName: "speaker.slash")
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text("No sound from the Mac. If something is playing, allow Tunescoop in System Settings, Privacy & Security, Screen & System Audio Recording.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Open System Settings", action: model.openSystemAudioSettings)
                    .controlSize(.small)
            }
        }
        .accessibilityElement(children: .contain)
    }
}

/// Microphone or the Mac's own audio.
private struct SourcePicker: View {
    @Binding var selection: AudioSource
    let enabled: Bool

    var body: some View {
        Picker("Listen to", selection: $selection) {
            ForEach(AudioSource.allCases) { source in
                Label(source.label, systemImage: source.symbol)
                    .tag(source)
            }
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .disabled(!enabled)
        .accessibilityLabel("Listen to")
    }
}

// MARK: - Header

private struct HeaderRow: View {
    let model: SessionViewModel

    var body: some View {
        HStack(spacing: Theme.Spacing.s) {
            Text("Tunescoop")
                .font(.headline)
                .fontDesign(.rounded)
                .fontWeight(.semibold)
            Spacer()
            StatusPill(phase: model.phase, animate: model.isPopoverVisible)
            Menu {
                if case .signedIn = model.auth {
                    Button("Sign Out of Spotify", action: model.signOut)
                        .disabled(model.phase != .idle)
                    Button("Change Spotify App…", action: model.chooseAnotherSpotifyApp)
                        .disabled(model.phase != .idle)
                    Divider()
                }
                if model.canClearFoundList {
                    Button("Clear Found Songs", action: model.clearFoundList)
                    Divider()
                }
                if model.canOpenAtLogin {
                    Toggle("Open at Login", isOn: Binding(
                        get: { model.opensAtLogin },
                        set: { model.setOpensAtLogin($0) }
                    ))
                    Divider()
                }
                if model.canCheckForUpdates {
                    Button("Check for Updates…", action: model.checkForUpdatesNow)
                    Toggle("Check for Updates Automatically", isOn: Binding(
                        get: { model.checksForUpdates },
                        set: { model.checksForUpdates = $0 }
                    ))
                    if let version = model.appVersion {
                        Text("Tunescoop \(version)")
                    }
                    Divider()
                }
                Button("Quit Tunescoop", action: model.quit)
                    .keyboardShortcut("q")
            } label: {
                Image(systemName: "gearshape")
                    .foregroundStyle(.secondary)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .accessibilityLabel("Settings")
        }
    }
}

private struct StatusPill: View {
    let phase: SessionState
    let animate: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorSchemeContrast) private var contrast

    private var label: String {
        switch phase {
        case .idle: "Idle"
        case .listening: "Listening"
        case .stopping: "Stopping"
        }
    }

    private var color: Color {
        switch phase {
        case .idle: .secondary
        case .listening: Theme.accent
        case .stopping: .orange
        }
    }

    var body: some View {
        HStack(spacing: 5) {
            if phase == .listening {
                TimelineView(.animation(minimumInterval: 1 / 30, paused: !animate || reduceMotion)) { context in
                    Circle()
                        .fill(color)
                        .frame(width: 6, height: 6)
                        .opacity(dotOpacity(context.date))
                }
            }
            Text(label)
                .font(.caption.weight(.medium))
                .fontDesign(.rounded)
        }
        .foregroundStyle(color)
        .padding(.horizontal, Theme.Spacing.s)
        .padding(.vertical, 3)
        .background(Capsule(style: .continuous).fill(color.opacity(contrast == .increased ? 0.3 : 0.15)))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Status: \(label)")
    }

    private func dotOpacity(_ date: Date) -> Double {
        guard animate, !reduceMotion else { return 1 }
        let t = date.timeIntervalSinceReferenceDate
        return 0.35 + 0.65 * (0.5 + 0.5 * sin(t * 2 * .pi / 1.6))
    }
}

// MARK: - Cards

private struct ControlCard: View {
    @Bindable var model: SessionViewModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        VStack(spacing: Theme.Spacing.m) {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                let clock = clockDisplay(at: context.date)
                VStack(spacing: Theme.Spacing.s) {
                    ListeningButton(
                        phase: model.phase,
                        remainingFraction: model.remainingFraction(at: context.date),
                        accessibilityStatus: clock.spoken,
                        enabled: model.phase == .listening || model.canStart,
                        action: model.toggleListening
                    )
                    Text(clock.text)
                        .font(.system(.title2, design: .rounded, weight: .medium))
                        .monospacedDigit()
                        .contentTransition(.numericText(countsDown: clock.countsDown))
                        .animation(reduceMotion ? nil : .smooth(duration: 0.25), value: clock.text)
                        .foregroundStyle(model.phase == .idle ? .secondary : .primary)
                        .accessibilityLabel(clock.spoken)
                }
            }
            DurationChips(
                selection: $model.duration,
                customMinutes: $model.customMinutes,
                enabled: model.phase == .idle
            )
            if AudioSource.systemAvailable {
                SourcePicker(selection: $model.audioSource, enabled: model.phase == .idle)
            }
        }
        .padding(Theme.Spacing.l)
        .frame(maxWidth: .infinity)
        .card()
    }

    /// Countdown for timed sessions; time spent listening when there is no limit.
    private func clockDisplay(at date: Date) -> (text: String, spoken: String, countsDown: Bool) {
        if let remaining = model.remainingSeconds(at: date) {
            let spoken = model.phase == .idle
                ? "Session length \(spokenDuration(remaining))"
                : "\(spokenDuration(remaining)) remaining"
            return (clockText(remaining), spoken, true)
        }
        if model.phase == .idle {
            return ("No limit", "No time limit", true)
        }
        let elapsed = model.elapsedSeconds(at: date)
        return (clockText(elapsed), "Listening for \(spokenDuration(elapsed)), no time limit", false)
    }
}

private struct SignInCard: View {
    let model: SessionViewModel

    var body: some View {
        Group {
            if model.spotifyAppMissing || model.showsSpotifyAppSetup {
                SpotifyAppSetup(model: model)
            } else {
                signIn
            }
        }
        .padding(Theme.Spacing.xl)
        .frame(maxWidth: .infinity)
        .card()
    }

    private var signIn: some View {
        VStack(spacing: Theme.Spacing.m) {
            Text("Tunescoop adds the songs it hears to one of your Spotify playlists.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            if model.auth == .signingIn {
                ProgressView()
                    .controlSize(.small)
                Text("Finish signing in in your browser.")
                    .font(.callout)
                Button("Cancel", action: model.cancelSignIn)
                    .buttonStyle(.borderless)
            } else {
                Button("Sign in to Spotify", action: model.signIn)
                    .buttonStyle(.borderedProminent)
                    .tint(Theme.accent)
                    .controlSize(.large)
                    .disabled(model.engineStatus != .running)
                Button("Listen without Spotify", action: model.useListOnly)
                    .disabled(model.engineStatus != .running)
                HStack(spacing: Theme.Spacing.xs) {
                    Button(model.ownClientID != nil ? "Change Spotify app" : "Set up your Spotify app") {
                        model.showsSpotifyAppSetup = true
                    }
                    .buttonStyle(.link)
                }
                .font(.caption)
            }
        }
    }
}

private struct ConnectingCard: View {
    let engineStatus: EngineClient.Status

    var body: some View {
        HStack(spacing: Theme.Spacing.s) {
            if engineStatus == .running || engineStatus == .notStarted {
                ProgressView().controlSize(.small)
                Text("Starting…")
                    .foregroundStyle(.secondary)
            } else {
                Image(systemName: "exclamationmark.triangle")
                    .foregroundStyle(.secondary)
                Text("The engine is not running.")
                    .foregroundStyle(.secondary)
            }
        }
        .padding(Theme.Spacing.xl)
        .frame(maxWidth: .infinity)
        .card()
    }
}

private struct SummaryRow: View {
    let summary: SummaryPayload
    let listOnly: Bool
    let onDone: () -> Void

    private var first: String {
        listOnly ? "Found \(summary.found)" : "Added \(summary.added)"
    }

    var body: some View {
        HStack {
            Text("\(first) · Skipped \(summary.skipped) · No match \(summary.noMatch)")
                .font(.callout)
                .monospacedDigit()
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            Spacer(minLength: Theme.Spacing.s)
            Button("Done", action: onDone)
                .controlSize(.small)
        }
        .accessibilityElement(children: .contain)
    }
}

// MARK: - Scoops

private struct ScoopsSection: View {
    let model: SessionViewModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var copied = false

    private let rowHeight: CGFloat = 48

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.s) {
            HStack {
                Text(model.listIsFromEarlierLaunch
                    ? "Found last time"
                    : model.isListOnlyMode || model.sessionIsListOnly ? "Found this session" : "Scooped this session")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                if model.isAddingList {
                    Text("Adding \(min(model.addingDone + 1, model.addingTotal)) of \(model.addingTotal)…")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                } else if model.canAddList {
                    Button("Add to Playlist", action: model.addListToPlaylist)
                        .buttonStyle(.borderless)
                        .controlSize(.small)
                        .help("Add these songs to \(model.selectedPlaylist?.name ?? "the chosen playlist")")
                }
                if !model.scoops.isEmpty {
                    Button(copied ? "Copied" : "Copy") {
                        model.copySongList()
                        copied = true
                    }
                    .buttonStyle(.borderless)
                    .controlSize(.small)
                    .help("Copy the songs as text, one per line")
                    .onChange(of: model.scoops) { copied = false }
                }
                Text("\(model.addedCount)")
                    .font(.subheadline)
                    .fontDesign(.rounded)
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
            }
            .accessibilityElement(children: .combine)

            if model.scoops.isEmpty {
                EmptyScoops(listening: model.phase != .idle)
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: Theme.Spacing.s) {
                        ForEach(model.scoops) { scoop in
                            ScoopRow(scoop: scoop) { model.openInSpotify(scoop) }
                                .frame(height: 40)
                                .transition(
                                    reduceMotion
                                        ? .opacity
                                        : .move(edge: .top).combined(with: .opacity)
                                )
                        }
                    }
                    .animation(
                        reduceMotion
                            ? .easeInOut(duration: 0.2)
                            : .spring(response: 0.4, dampingFraction: 0.8),
                        value: model.scoops
                    )
                }
                .frame(height: min(CGFloat(model.scoops.count), 5) * rowHeight)
                .scrollIndicators(.automatic)
            }
        }
    }
}

private struct EmptyScoops: View {
    let listening: Bool

    var body: some View {
        VStack(spacing: Theme.Spacing.s) {
            Image(systemName: "music.note.list")
                .font(.system(size: 30))
                .foregroundStyle(.tertiary)
            Text(listening
                ? "Songs will show up here as they are found."
                : "Start listening and songs will show up here.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, Theme.Spacing.l)
    }
}

// MARK: - Banners

/// Open at Login is on, but macOS wants it allowed in System Settings.
private struct LoginApprovalNote: View {
    let model: SessionViewModel

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.s) {
            Image(systemName: "person.badge.clock")
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text("To open Tunescoop at login, allow it in System Settings, General, Login Items.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Open System Settings", action: model.openLoginItemSettings)
                    .controlSize(.small)
            }
        }
        .accessibilityElement(children: .contain)
    }
}

/// A newer release is on GitHub.
private struct UpdateNotice: View {
    let update: AvailableUpdate
    let model: SessionViewModel
    @Environment(\.colorSchemeContrast) private var contrast

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.s) {
            Image(systemName: "arrow.down.circle.fill")
                .foregroundStyle(Theme.accent)
            Text("Tunescoop \(update.version) is available.")
                .font(.callout)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button("Download", action: model.downloadUpdate)
                .controlSize(.small)
            Button(action: model.dismissUpdate) {
                Image(systemName: "xmark")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Dismiss")
        }
        .padding(Theme.Spacing.m)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.chip, style: .continuous)
                .fill(Theme.accent.opacity(contrast == .increased ? 0.25 : 0.12))
        )
        .accessibilityElement(children: .contain)
    }
}

private struct BannerView: View {
    let banner: Banner
    let model: SessionViewModel
    @Environment(\.colorSchemeContrast) private var contrast

    var body: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.s) {
            Image(systemName: icon)
                .foregroundStyle(banner.kind == .info ? Color.secondary : Color.orange)
            VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                Text(banner.message)
                    .font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                if banner.kind == .microphone {
                    Button("Open System Settings", action: model.openMicrophoneSettings)
                        .controlSize(.small)
                }
            }
            Spacer(minLength: 0)
            if banner.kind != .microphone {
                Button {
                    model.dismiss(banner)
                } label: {
                    Image(systemName: "xmark")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Dismiss")
            }
        }
        .padding(Theme.Spacing.m)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.chip, style: .continuous)
                .fill(tint.opacity(contrast == .increased ? 0.25 : 0.12))
        )
        .accessibilityElement(children: .contain)
    }

    private var icon: String {
        switch banner.kind {
        case .microphone: "mic.slash"
        case .info: "checkmark.circle"
        case .recoverable, .persistent: "exclamationmark.triangle.fill"
        }
    }

    private var tint: Color { banner.kind == .info ? .secondary : .orange }
}

// MARK: - Window visibility

/// Reports whether the popover's window is on screen, so looping animations
/// can stop while it is closed.
private struct WindowVisibilityTracker: NSViewRepresentable {
    let onChange: (Bool) -> Void

    func makeNSView(context: Context) -> TrackingView {
        let view = TrackingView()
        view.onChange = onChange
        return view
    }

    func updateNSView(_ nsView: TrackingView, context: Context) {
        nsView.onChange = onChange
    }

    final class TrackingView: NSView {
        var onChange: ((Bool) -> Void)?
        private var observers: [NSObjectProtocol] = []

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observers.forEach(NotificationCenter.default.removeObserver)
            observers = []
            guard let window else { return }
            let center = NotificationCenter.default
            for name in [NSWindow.didBecomeKeyNotification, NSWindow.didChangeOcclusionStateNotification] {
                observers.append(center.addObserver(forName: name, object: window, queue: .main) { [weak self] _ in
                    self?.report()
                })
            }
            observers.append(center.addObserver(
                forName: NSWindow.didResignKeyNotification, object: window, queue: .main
            ) { [weak self] _ in
                self?.onChange?(false)
            })
            report()
        }

        private func report() {
            guard let window else { return }
            onChange?(window.isVisible && window.occlusionState.contains(.visible))
        }

        deinit {
            observers.forEach(NotificationCenter.default.removeObserver)
        }
    }
}
