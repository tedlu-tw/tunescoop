import Foundation

/// Where the engine's Python and package live.
///
/// Resolution order:
/// 1. Environment: TUNESCOOP_PYTHON and TUNESCOOP_ENGINE_DIR.
/// 2. UserDefaults: "pythonPath" and "engineDirectory".
/// 3. The Python embedded in the app bundle (packaged builds):
///    Contents/Resources/engine/<arm64|x86_64>/python/bin/python3.
/// 4. The first `engine/.venv/bin/python` found walking up from the app's
///    executable, then from the current directory. This finds the repo when
///    the app is run with `swift run` from `app/`.
struct EngineLocation: Equatable {
    let python: URL
    let engineDirectory: URL
    /// True for the Python embedded in a packaged app.
    var isBundled = false

    static var bundleArchitecture: String {
        #if arch(arm64)
            "arm64"
        #else
            "x86_64"
        #endif
    }

    static func resolve(
        environment: [String: String] = ProcessInfo.processInfo.environment,
        defaults: UserDefaults = .standard,
        fileManager: FileManager = .default
    ) -> EngineLocation? {
        let python = environment["TUNESCOOP_PYTHON"] ?? defaults.string(forKey: "pythonPath")
        let engineDir = environment["TUNESCOOP_ENGINE_DIR"] ?? defaults.string(forKey: "engineDirectory")
        if let python {
            let pythonURL = URL(fileURLWithPath: python)
            // engine/.venv/bin/python -> engine/
            let dir = engineDir.map { URL(fileURLWithPath: $0) }
                ?? pythonURL.deletingLastPathComponent().deletingLastPathComponent()
                    .deletingLastPathComponent()
            return EngineLocation(python: pythonURL, engineDirectory: dir)
        }

        if let resources = Bundle.main.resourceURL {
            let root = resources.appendingPathComponent("engine/\(bundleArchitecture)")
            let candidate = root.appendingPathComponent("python/bin/python3")
            if fileManager.isExecutableFile(atPath: candidate.path) {
                return EngineLocation(python: candidate, engineDirectory: root, isBundled: true)
            }
        }

        var starts: [URL] = []
        if let exe = Bundle.main.executableURL { starts.append(exe.deletingLastPathComponent()) }
        starts.append(URL(fileURLWithPath: fileManager.currentDirectoryPath))
        for start in starts {
            var dir = start.standardizedFileURL
            while dir.path != "/" {
                let candidate = dir.appendingPathComponent("engine/.venv/bin/python")
                if fileManager.isExecutableFile(atPath: candidate.path) {
                    return EngineLocation(
                        python: candidate,
                        engineDirectory: dir.appendingPathComponent("engine")
                    )
                }
                dir = dir.deletingLastPathComponent()
            }
        }
        return nil
    }
}

/// Splits a byte stream into lines. Used only from the pipe's reading queue.
private final class LineSplitter {
    private var buffer = Data()

    func append(_ data: Data) -> [Data] {
        buffer.append(data)
        var lines: [Data] = []
        while let newline = buffer.firstIndex(of: 0x0A) {
            let line = buffer[buffer.startIndex..<newline]
            if !line.isEmpty { lines.append(Data(line)) }
            buffer.removeSubrange(buffer.startIndex...newline)
        }
        return lines
    }
}

/// Runs `python -m tunescoop serve` and talks to it with JSON lines.
///
/// Restarts the engine if it exits unexpectedly (1 s, doubling to 30 s).
/// The engine stops by itself when its stdin closes, so the engine also
/// exits if this app crashes.
@MainActor
final class EngineClient {
    enum Status: Equatable {
        case notStarted
        case running
        case restarting(after: TimeInterval)
        case notFound
        case failedToLaunch(String)
    }

    var onEvent: ((EngineEvent) -> Void)?
    var onStatus: ((Status) -> Void)?
    /// Called each time a new engine process is ready for commands.
    var onLaunch: (() -> Void)?

    private(set) var status: Status = .notStarted {
        didSet { onStatus?(status) }
    }

    private var process: Process?
    private var stdin: FileHandle?
    private var wantsRunning = false
    private var restartDelay: TimeInterval = 1
    private var launchedAt = Date.distantPast
    private let decoder = JSONDecoder()

    func start() {
        wantsRunning = true
        launch()
    }

    func send(_ command: EngineCommand) {
        guard let stdin else { return }
        do {
            try stdin.write(contentsOf: command.jsonLine())
        } catch {
            FileHandle.standardError.write(Data("Tunescoop: could not write to engine: \(error)\n".utf8))
        }
    }

    /// Stop the engine for good (app quitting). Blocks for at most about 4 s.
    func shutdown() {
        wantsRunning = false
        guard let process, process.isRunning else { return }
        // Closing stdin asks the engine to stop the session and exit.
        try? stdin?.close()
        stdin = nil
        if waitForExit(process, seconds: 3) { return }
        process.terminate()  // SIGTERM
        if waitForExit(process, seconds: 1) { return }
        kill(process.processIdentifier, SIGKILL)
    }

    /// Stop the engine and start a new one, for example after the Spotify
    /// app changed. Blocks for at most about 4 s.
    func restart() {
        shutdown()
        process = nil
        stdin = nil
        restartDelay = 1
        start()
    }

    private func waitForExit(_ process: Process, seconds: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(seconds)
        while process.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.05)
        }
        return !process.isRunning
    }

    private func launch() {
        guard wantsRunning else { return }
        guard let location = EngineLocation.resolve() else {
            status = .notFound
            return
        }

        let process = Process()
        process.executableURL = location.python
        // Bundled Python: -I ignores the user's Python settings and folders;
        // -B never writes .pyc files, which would change the signed bundle.
        process.arguments = (location.isBundled ? ["-I", "-B"] : []) + ["-m", "tunescoop", "serve"]
        process.currentDirectoryURL = location.engineDirectory
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONUNBUFFERED"] = "1"
        // The Spotify app is the person's own: its client ID comes from the
        // app's settings. A packaged app uses nothing else, not even a
        // client ID or .env file in the environment it was started from;
        // development runs fall back to the repo's .env.
        if let ownClientID = SpotifyAppSettings.ownClientID {
            environment["SPOTIFY_CLIENT_ID"] = ownClientID
        } else if location.isBundled {
            environment["SPOTIFY_CLIENT_ID"] = nil
        }
        if location.isBundled {
            environment["TUNESCOOP_ENV_FILE"] = nil
            environment["SPOTIFY_REDIRECT_URI"] = SpotifyAppSettings.redirectURI
        }
        // The helper that records the Mac's audio is built next to the
        // app's executable (Contents/MacOS in a packaged app).
        if let helper = Bundle.main.executableURL?.deletingLastPathComponent()
            .appendingPathComponent("TunescoopSystemAudio"),
            FileManager.default.isExecutableFile(atPath: helper.path)
        {
            environment["TUNESCOOP_SYSTEM_AUDIO_HELPER"] = helper.path
        }
        process.environment = environment

        let input = Pipe()
        let output = Pipe()
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.standardError  // engine logs

        let splitter = LineSplitter()
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            let lines = splitter.append(data)
            guard !lines.isEmpty else { return }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    for line in lines { self?.receive(line) }
                }
            }
        }
        process.terminationHandler = { [weak self] finished in
            let code = finished.terminationStatus
            DispatchQueue.main.async {
                MainActor.assumeIsolated { self?.processExited(finished, code: code) }
            }
        }

        do {
            try process.run()
        } catch {
            status = .failedToLaunch(error.localizedDescription)
            scheduleRestart()
            return
        }
        self.process = process
        stdin = input.fileHandleForWriting
        launchedAt = Date()
        status = .running
        onLaunch?()
    }

    private func receive(_ line: Data) {
        do {
            onEvent?(try decoder.decode(EngineEvent.self, from: line))
        } catch {
            let text = String(decoding: line, as: UTF8.self)
            FileHandle.standardError.write(Data("Tunescoop: unreadable engine line: \(text)\n".utf8))
        }
    }

    private func processExited(_ finished: Process, code: Int32) {
        guard finished === process else { return }
        process = nil
        stdin = nil
        guard wantsRunning else { return }
        FileHandle.standardError.write(Data("Tunescoop: engine exited with status \(code)\n".utf8))
        // A run that lasted a while resets the backoff.
        if Date().timeIntervalSince(launchedAt) > 60 { restartDelay = 1 }
        scheduleRestart()
    }

    private func scheduleRestart() {
        guard wantsRunning else { return }
        let delay = restartDelay
        restartDelay = min(restartDelay * 2, 30)
        status = .restarting(after: delay)
        DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
            MainActor.assumeIsolated { self?.launch() }
        }
    }
}
