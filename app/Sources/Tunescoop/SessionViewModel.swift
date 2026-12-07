import AppKit
import Observation
import SwiftUI

struct Banner: Identifiable, Equatable {
    enum Kind: Equatable {
        /// Dismissible; goes away after 6 seconds.
        case recoverable
        /// Stays until dismissed or the cause is fixed.
        case persistent
        /// Microphone access denied; offers to open System Settings.
        case microphone
        /// A short confirmation; goes away after 6 seconds.
        case info
    }

    let id = UUID()
    let code: String
    let message: String
    let kind: Kind
}

enum DurationChoice: Hashable {
    case minutes(Int)
    /// No time limit: listen until stopped.
    case unlimited
    case custom

    static let presets: [DurationChoice] = [
        .minutes(30), .minutes(60), .minutes(120), .unlimited, .custom,
    ]

    /// Chip text. The custom chip shows the chosen length once selected.
    func label(customMinutes: Int, selected: Bool) -> String {
        switch self {
        case let .minutes(m): Self.lengthText(m)
        case .unlimited: "No limit"
        case .custom: selected ? Self.lengthText(customMinutes) : "Custom"
        }
    }

    /// "45 min", "2 hr", "1h 15m" (short enough for five chips in a row).
    static func lengthText(_ minutes: Int) -> String {
        let h = minutes / 60
        let m = minutes % 60
        if h == 0 { return "\(m) min" }
        return m == 0 ? "\(h) hr" : "\(h)h \(m)m"
    }
}

@MainActor
@Observable
final class SessionViewModel {
    enum AuthState: Equatable {
        case unknown
        case signedOut
        case signingIn
        case signedIn(name: String?)
    }

    // Engine and account
    private(set) var auth: AuthState = .unknown
    private(set) var engineStatus: EngineClient.Status = .notStarted

    // Session
    private(set) var phase: SessionState = .idle
    private(set) var endDate: Date?
    private(set) var sessionStartDate: Date?
    private(set) var sessionIsUnlimited = false
    private(set) var sessionTotalSeconds = 0
    private(set) var scoops: [Scoop] = [] {
        didSet { if scoops != oldValue { saveFoundList() } }
    }
    private(set) var summary: SummaryPayload?
    private(set) var startRequested = false
    /// The current or last session lists songs without adding them.
    private(set) var sessionIsListOnly = false
    /// The list was found before Tunescoop last quit.
    private(set) var listIsFromEarlierLaunch = false

    // Choices
    var duration: DurationChoice = .minutes(30)
    var customMinutes = 45
    private(set) var playlists: [PlaylistItem] = []
    var selectedPlaylistID: String? {
        didSet { UserDefaults.standard.set(selectedPlaylistID, forKey: "selectedPlaylistID") }
    }

    /// What sessions listen to. Falls back to the microphone where the
    /// Mac's audio cannot be recorded.
    var audioSource: AudioSource = AudioSource(
        rawValue: UserDefaults.standard.string(forKey: "audioSource") ?? ""
    ) ?? .mic {
        didSet { UserDefaults.standard.set(audioSource.rawValue, forKey: "audioSource") }
    }

    /// The source of the current or last session.
    private(set) var sessionSource: AudioSource = .mic
    /// Silent clips in a row from the Mac's audio.
    private(set) var silentClips = 0

    /// Listen and list songs without signing in to Spotify.
    private(set) var listOnly = UserDefaults.standard.bool(forKey: "listOnly") {
        didSet { UserDefaults.standard.set(listOnly, forKey: "listOnly") }
    }

    // Spotify app
    /// The engine has no Spotify client ID to sign in with.
    private(set) var spotifyAppMissing = false
    /// Client ID of the person's own Spotify app, if they set one up.
    private(set) var ownClientID = SpotifyAppSettings.ownClientID
    /// Show the steps for using your own Spotify app instead of sign-in.
    var showsSpotifyAppSetup = false
    /// Open the browser sign-in once the restarted engine reports it is
    /// signed out (after a new Spotify app was saved).
    @ObservationIgnored private var signInAfterRestart = false

    // Adding a list later
    /// Songs sent in the current `add_tracks`, and how many have a result.
    private(set) var addingTotal = 0
    private(set) var addingDone = 0
    @ObservationIgnored private var addingPlaylistName = ""

    // Updates
    /// A newer release than this app, until dismissed.
    private(set) var availableUpdate: AvailableUpdate?
    /// Check GitHub for a newer release once a day.
    var checksForUpdates = UserDefaults.standard.object(forKey: "checkForUpdates") as? Bool ?? true {
        didSet {
            UserDefaults.standard.set(checksForUpdates, forKey: "checkForUpdates")
            if !checksForUpdates { availableUpdate = nil }
        }
    }
    @ObservationIgnored private let updateChecker = UpdateChecker()
    @ObservationIgnored private var updateTask: Task<Void, Never>?

    // UI
    private(set) var banners: [Banner] = []
    var isPopoverVisible = false {
        // Login items can be changed in System Settings too.
        didSet { if isPopoverVisible { refreshLoginItem() } }
    }

    // Open at login
    private(set) var loginItemStatus: LoginItem.Status = LoginItem.isAvailable ? LoginItem.status : .off

    @ObservationIgnored private let engine: EngineClient
    @ObservationIgnored private let foundList: FoundListStore

    init(engine: EngineClient? = nil, foundList: FoundListStore = FoundListStore()) {
        let engine = engine ?? EngineClient()
        self.engine = engine
        self.foundList = foundList
        selectedPlaylistID = UserDefaults.standard.string(forKey: "selectedPlaylistID")
        let saved = foundList.load()
        if !saved.isEmpty {
            sessionIsListOnly = true
            listIsFromEarlierLaunch = true
            scoops = saved
        }
        engine.onEvent = { [weak self] event in self?.handle(event) }
        engine.onStatus = { [weak self] status in self?.engineStatusChanged(status) }
        engine.onLaunch = { [weak self] in self?.engine.send(.authStatus) }
        engine.start()
        startUpdateChecks()
    }

    // MARK: - Derived

    var isListening: Bool { phase == .listening }
    var addedCount: Int { scoops.count }

    var isSignedIn: Bool {
        if case .signedIn = auth { return true }
        return false
    }

    /// The source the next session will use.
    var effectiveAudioSource: AudioSource {
        audioSource == .system && !AudioSource.systemAvailable ? .mic : audioSource
    }

    /// The Mac's audio has been silent for a while: nothing is playing, or
    /// macOS is not letting Tunescoop record it.
    var showsSilenceHint: Bool {
        phase == .listening && sessionSource == .system && silentClips >= 2
    }

    /// Sessions list songs instead of adding them: chosen, and not signed in.
    var isListOnlyMode: Bool { listOnly && !isSignedIn }

    /// Chosen session length in seconds; nil for no time limit.
    var selectedDurationSeconds: Int? {
        switch duration {
        case let .minutes(m): m * 60
        case .unlimited: nil
        case .custom: customMinutes * 60
        }
    }

    var selectedPlaylist: PlaylistItem? {
        playlists.first { $0.id == selectedPlaylistID }
    }

    var canStart: Bool {
        phase == .idle && !startRequested && engineStatus == .running && !isAddingList
            && (isListOnlyMode || (isSignedIn && selectedPlaylist != nil))
    }

    /// Seconds left in the session at `date`, or the chosen duration when
    /// idle. Nil when there is no time limit.
    func remainingSeconds(at date: Date) -> Int? {
        if phase == .idle { return selectedDurationSeconds }
        guard let endDate, !sessionIsUnlimited else { return nil }
        return max(0, Int(endDate.timeIntervalSince(date).rounded(.up)))
    }

    /// Seconds since the session started listening.
    func elapsedSeconds(at date: Date) -> Int {
        guard let sessionStartDate, phase != .idle else { return 0 }
        return max(0, Int(date.timeIntervalSince(sessionStartDate)))
    }

    /// Fraction of the session left, for the progress ring. Full when there
    /// is no time limit.
    func remainingFraction(at date: Date) -> Double {
        guard phase != .idle, sessionTotalSeconds > 0,
              let remaining = remainingSeconds(at: date) else { return 1 }
        return min(1, Double(remaining) / Double(sessionTotalSeconds))
    }

    // MARK: - Actions

    func toggleListening() {
        switch phase {
        case .idle: start()
        case .listening: stop()
        case .stopping: break
        }
    }

    func start() {
        guard canStart else { return }
        let playlistID = isListOnlyMode ? nil : selectedPlaylist?.id
        sessionIsListOnly = playlistID == nil
        listIsFromEarlierLaunch = false
        scoops = []
        summary = nil
        startRequested = true
        sessionTotalSeconds = selectedDurationSeconds ?? 0
        sessionIsUnlimited = selectedDurationSeconds == nil
        sessionStartDate = nil
        silentClips = 0
        let source = effectiveAudioSource
        sessionSource = source
        let duration = selectedDurationSeconds
        Task { [weak self] in
            // Only the microphone needs microphone access. macOS asks about
            // recording the Mac's audio itself when the recording starts.
            let allowed = source == .mic ? await MicrophonePermission.ensureAllowed() : true
            guard let self else { return }
            guard allowed else {
                self.startRequested = false
                self.showError(ErrorPayload(
                    code: "mic_permission_denied",
                    message: "Microphone access is denied.",
                    recoverable: false
                ))
                return
            }
            self.engine.send(.start(durationSeconds: duration, playlistID: playlistID, source: source))
        }
    }

    func stop() {
        engine.send(.stop)
    }

    func signIn() {
        auth = .signingIn
        engine.send(.signIn)
    }

    func cancelSignIn() {
        engine.send(.cancelSignIn)
    }

    func signOut() {
        engine.send(.signOut)
    }

    /// Listen without Spotify: songs are listed in the popover only.
    func useListOnly() {
        showsSpotifyAppSetup = false
        listOnly = true
    }

    /// Leave list-only mode and sign in to Spotify.
    func signInFromListOnly() {
        listOnly = false
        if !spotifyAppMissing { signIn() }
    }

    /// Open the song in Spotify: a search for its title and artist, since
    /// Shazam does not give the Spotify track. Uses the Spotify app when it
    /// is installed, otherwise the web player.
    func openInSpotify(_ scoop: Scoop) {
        let unreserved = CharacterSet(
            charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~"
        )
        guard let query = "\(scoop.title) \(scoop.artist)"
            .addingPercentEncoding(withAllowedCharacters: unreserved),
            let appURL = URL(string: "spotify:search:\(query)"),
            let webURL = URL(string: "https://open.spotify.com/search/\(query)")
        else { return }
        let workspace = NSWorkspace.shared
        workspace.open(workspace.urlForApplication(toOpen: appURL) != nil ? appURL : webURL)
    }

    /// Copy this session's songs, oldest first, one "Title – Artist" per line.
    func copySongList() {
        let text = scoops.reversed().map { "\($0.title) – \($0.artist)" }.joined(separator: "\n")
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text + "\n", forType: .string)
    }

    /// Sign out and show the steps for switching to another Spotify app.
    func chooseAnotherSpotifyApp() {
        showsSpotifyAppSetup = true
        signOut()
    }

    /// Save this Spotify app and sign in through it.
    func useOwnSpotifyApp(clientID: String) {
        guard phase == .idle, let id = SpotifyAppSettings.normalized(clientID) else { return }
        SpotifyAppSettings.ownClientID = id
        ownClientID = id
        signInAfterRestart = true
        restartEngine()
    }

    /// The engine reads the Spotify settings when it starts.
    private func restartEngine() {
        showsSpotifyAppSetup = false
        spotifyAppMissing = false
        auth = .unknown
        playlists = []
        banners.removeAll { ["config", "sign_in_failed", "spotify_auth", "not_signed_in"].contains($0.code) }
        engine.restart()
    }

    func refreshPlaylists() {
        engine.send(.listPlaylists)
    }

    func dismissSummary() {
        summary = nil
    }

    func dismiss(_ banner: Banner) {
        banners.removeAll { $0.id == banner.id }
    }

    func openMicrophoneSettings() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone") {
            NSWorkspace.shared.open(url)
        }
    }

    /// Where macOS lists apps allowed to record the Mac's audio.
    func openSystemAudioSettings() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture") {
            NSWorkspace.shared.open(url)
        }
    }

    // MARK: - Adding a list later

    var isAddingList: Bool { addingTotal > 0 }

    /// Listed songs that are not in a playlist yet.
    var songsToAdd: [Scoop] { scoops.filter(\.canBeAdded) }

    /// After listing songs without Spotify and then signing in.
    var canAddList: Bool {
        isSignedIn && phase == .idle && !startRequested && !isAddingList
            && selectedPlaylist != nil && !songsToAdd.isEmpty && engineStatus == .running
    }

    /// Match the listed songs on Spotify and add them to the chosen playlist.
    func addListToPlaylist() {
        guard canAddList, let playlist = selectedPlaylist else { return }
        let tracks = songsToAdd.reversed().compactMap(\.track)  // oldest first
        addingTotal = tracks.count
        addingDone = 0
        addingPlaylistName = playlist.name
        engine.send(.addTracks(playlistID: playlist.id, tracks: tracks))
    }

    /// Keep a list-only session's songs for the next launch. Any other
    /// session's songs are in the playlist already, so nothing is kept.
    private func saveFoundList() {
        do {
            try foundList.save(sessionIsListOnly ? scoops : [])
        } catch {
            showError(ErrorPayload(
                code: "found_list",
                message: "Could not save the found songs for next time. \(error.localizedDescription)",
                recoverable: true
            ))
        }
    }

    /// Clearing is offered for a list-only session's songs while idle.
    var canClearFoundList: Bool {
        sessionIsListOnly && !scoops.isEmpty && phase == .idle && !startRequested && !isAddingList
    }

    /// Remove the found songs from the popover and from the saved file.
    func clearFoundList() {
        guard canClearFoundList else { return }
        summary = nil
        listIsFromEarlierLaunch = false
        scoops = []
    }

    private func applyAddResult(_ payload: AddResultPayload) {
        addingDone += 1
        guard let index = scoops.firstIndex(where: {
            $0.track?.shazamKey == payload.shazamKey && !$0.wasAdded
        }) else { return }
        scoops[index].canRetry = false
        switch payload.outcome {
        case .added:
            scoops[index].spotifyURI = payload.spotifyURI
            scoops[index].note = nil
        case .duplicate:
            scoops[index].note = "Already in playlist"
        case .noSpotifyMatch:
            scoops[index].note = "Not on Spotify"
        case .error:
            scoops[index].note = "Not added"
            scoops[index].canRetry = true
        }
    }

    private func finishAdding(_ payload: AddDonePayload) {
        addingTotal = 0
        addingDone = 0
        var parts = ["Added \(payload.added) \(payload.added == 1 ? "song" : "songs") to \(addingPlaylistName)."]
        if payload.skipped > 0 {
            parts.append("\(payload.skipped) skipped.")
        }
        if payload.failed > 0 {
            parts.append("\(payload.failed) could not be added; try again.")
        }
        showInfo(parts.joined(separator: " "))
    }

    // MARK: - Open at login

    /// Only a packaged app can open at login.
    var canOpenAtLogin: Bool { LoginItem.isAvailable }

    var opensAtLogin: Bool { loginItemStatus != .off }

    func setOpensAtLogin(_ on: Bool) {
        do {
            try LoginItem.set(on)
        } catch {
            showError(ErrorPayload(
                code: "login_item",
                message: "Could not change Open at Login. \(error.localizedDescription)",
                recoverable: true
            ))
        }
        refreshLoginItem()
    }

    func refreshLoginItem() {
        guard LoginItem.isAvailable else { return }
        loginItemStatus = LoginItem.status
    }

    func openLoginItemSettings() {
        LoginItem.openSystemSettings()
    }

    // MARK: - Updates

    /// This app's version, for the gear menu; nil in development runs.
    var appVersion: String? { updateChecker.currentVersion?.description }

    /// False in development runs, which have no version to compare.
    var canCheckForUpdates: Bool { updateChecker.canCheck }

    private static let updateInterval: TimeInterval = 24 * 60 * 60

    /// Looks every hour whether a day has passed since the last successful
    /// check, so a Mac that was asleep or offline catches up.
    private func startUpdateChecks() {
        guard updateChecker.canCheck else { return }
        updateTask = Task { [weak self] in
            while !Task.isCancelled {
                await self?.checkForUpdatesIfDue()
                try? await Task.sleep(for: .seconds(60 * 60))
            }
        }
    }

    private func checkForUpdatesIfDue() async {
        guard checksForUpdates else { return }
        let defaults = UserDefaults.standard
        let last = defaults.object(forKey: "lastUpdateCheck") as? Date ?? .distantPast
        guard Date().timeIntervalSince(last) >= Self.updateInterval else { return }
        let update: AvailableUpdate?
        do {
            update = try await updateChecker.check()
        } catch {
            return  // Automatic checks fail quietly and try again in an hour.
        }
        defaults.set(Date(), forKey: "lastUpdateCheck")
        guard let update else { return }
        if update.version != defaults.string(forKey: "dismissedUpdateVersion") {
            availableUpdate = update
        }
    }

    /// From the gear menu: check now and say what was found.
    func checkForUpdatesNow() {
        Task { [weak self] in
            guard let self else { return }
            do {
                let update = try await updateChecker.check()
                UserDefaults.standard.set(Date(), forKey: "lastUpdateCheck")
                if let update {
                    availableUpdate = update
                } else {
                    showInfo("Tunescoop \(appVersion ?? "") is the latest version.")
                }
            } catch {
                showError(ErrorPayload(
                    code: "update_check",
                    message: "Could not check for updates. \(error.localizedDescription)",
                    recoverable: true
                ))
            }
        }
    }

    func downloadUpdate() {
        guard let availableUpdate else { return }
        NSWorkspace.shared.open(availableUpdate.pageURL)
    }

    /// Hide the notice; this version is not offered again.
    func dismissUpdate() {
        guard let availableUpdate else { return }
        UserDefaults.standard.set(availableUpdate.version, forKey: "dismissedUpdateVersion")
        self.availableUpdate = nil
    }

    private func showInfo(_ message: String) {
        let banner = Banner(code: "info", message: message, kind: .info)
        banners.removeAll { $0.code == "info" }
        banners.append(banner)
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(6))
            self?.dismiss(banner)
        }
    }

    func quit() {
        NSApp.terminate(nil)
    }

    /// Called from the app delegate when the app is quitting.
    func shutdownEngine() {
        engine.shutdown()
    }

    // MARK: - Events

    private func handle(_ event: EngineEvent) {
        switch event {
        case let .auth(payload):
            if payload.signedIn {
                auth = .signedIn(name: payload.displayName)
                signInAfterRestart = false
                listOnly = false
                spotifyAppMissing = false
                showsSpotifyAppSetup = false
                engine.send(.listPlaylists)
                banners.removeAll { $0.code == "spotify_auth" || $0.code == "not_signed_in" }
            } else {
                auth = .signedOut
                playlists = []
                if signInAfterRestart {
                    signInAfterRestart = false
                    signIn()
                }
            }

        case let .playlists(payload):
            playlists = payload.items
            if selectedPlaylist == nil {
                selectedPlaylistID = payload.items.first?.id
            }

        case let .state(payload):
            applyState(payload)

        case let .scoop(payload):
            let scoop = Scoop(
                title: payload.title,
                artist: payload.artist,
                coverURL: payload.coverURL.flatMap(URL.init(string:)),
                spotifyURI: payload.spotifyURI
            )
            scoops.insert(scoop, at: 0)
            silentClips = 0

        case let .found(payload):
            silentClips = 0
            scoops.insert(Scoop(
                title: payload.title,
                artist: payload.artist,
                coverURL: payload.coverURL.flatMap(URL.init(string:)),
                spotifyURI: nil,
                track: payload.trackRef
            ), at: 0)

        case .skipped, .noMatch:
            // Only counted in the end-of-session summary.
            silentClips = 0

        case .silence:
            silentClips += 1

        case let .error(payload):
            showError(payload)

        case let .summary(payload):
            summary = payload

        case let .addResult(payload):
            applyAddResult(payload)

        case let .addDone(payload):
            finishAdding(payload)

        case .unknown:
            break
        }
    }

    private func applyState(_ payload: StatePayload) {
        switch payload.state {
        case .listening:
            startRequested = false
            if phase != .listening, sessionStartDate == nil {
                sessionStartDate = Date()
            }
            if let remaining = payload.remainingSeconds {
                sessionIsUnlimited = false
                endDate = Date().addingTimeInterval(TimeInterval(remaining))
                if phase != .listening {
                    sessionTotalSeconds = max(sessionTotalSeconds, remaining)
                }
            } else {
                sessionIsUnlimited = true
                endDate = nil
            }
            banners.removeAll { $0.code == "mic_permission_denied" }
        case .stopping:
            break
        case .idle:
            startRequested = false
            endDate = nil
            sessionStartDate = nil
        }
        phase = payload.state
    }

    private func showError(_ payload: ErrorPayload) {
        startRequested = false
        if payload.code == "config" {
            // No Spotify client ID: the sign-in card shows how to add one.
            signInAfterRestart = false
            spotifyAppMissing = true
            auth = .signedOut
            return
        }
        if payload.code == "spotify_auth" || payload.code == "not_signed_in" {
            auth = .signedOut
        }
        let kind: Banner.Kind
        if payload.code == "mic_permission_denied" {
            kind = .microphone
        } else {
            kind = payload.recoverable ? .recoverable : .persistent
        }
        let message = kind == .microphone
            ? "Allow microphone access in System Settings, Privacy & Security, Microphone."
            : payload.message
        let banner = Banner(code: payload.code, message: message, kind: kind)
        banners.removeAll { $0.code == payload.code }
        banners.append(banner)
        if kind == .recoverable {
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(6))
                self?.dismiss(banner)
            }
        }
    }

    private func engineStatusChanged(_ status: EngineClient.Status) {
        engineStatus = status
        banners.removeAll { $0.code == "engine" }
        switch status {
        case .running, .notStarted:
            break
        case .restarting:
            // The session, if any, ended with the old process.
            phase = .idle
            endDate = nil
            startRequested = false
            addingTotal = 0
            addingDone = 0
            banners.append(Banner(
                code: "engine",
                message: "The engine stopped unexpectedly. Restarting it.",
                kind: .persistent
            ))
        case .notFound:
            banners.append(Banner(
                code: "engine",
                message: "Could not find the engine. Set TUNESCOOP_PYTHON to engine/.venv/bin/python.",
                kind: .persistent
            ))
        case let .failedToLaunch(reason):
            banners.append(Banner(
                code: "engine",
                message: "Could not start the engine: \(reason)",
                kind: .persistent
            ))
        }
    }
}
