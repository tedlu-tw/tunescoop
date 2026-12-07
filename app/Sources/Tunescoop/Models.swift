import Foundation

// Codable mirrors of engine/src/tunescoop/ipc/protocol.py. Field names match
// the JSON exactly through explicit CodingKeys.

// MARK: - Events (engine to app)

struct AuthPayload: Codable, Equatable {
    let signedIn: Bool
    let displayName: String?

    enum CodingKeys: String, CodingKey {
        case signedIn = "signed_in"
        case displayName = "display_name"
    }
}

struct PlaylistItem: Codable, Equatable, Identifiable, Hashable {
    let id: String
    let name: String
    let trackCount: Int?
    let owned: Bool

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case trackCount = "track_count"
        case owned
    }
}

struct PlaylistsPayload: Codable, Equatable {
    let items: [PlaylistItem]
}

enum SessionState: String, Codable {
    case idle
    case listening
    case stopping
}

struct StatePayload: Codable, Equatable {
    let state: SessionState
    let remainingSeconds: Int?

    enum CodingKeys: String, CodingKey {
        case state
        case remainingSeconds = "remaining_seconds"
    }
}

struct ScoopPayload: Codable, Equatable {
    let title: String
    let artist: String
    let coverURL: String?
    let spotifyURI: String
    let at: String

    enum CodingKeys: String, CodingKey {
        case title
        case artist
        case coverURL = "cover_url"
        case spotifyURI = "spotify_uri"
        case at
    }
}

/// A song identified in a session without a playlist (list only).
struct FoundPayload: Codable, Equatable {
    let title: String
    let artist: String
    let coverURL: String?
    let at: String

    enum CodingKeys: String, CodingKey {
        case title
        case artist
        case coverURL = "cover_url"
        case at
    }
}

enum SkipReason: String, Codable {
    case duplicate
    case noSpotifyMatch = "no_spotify_match"
}

struct SkippedPayload: Codable, Equatable {
    let title: String
    let artist: String
    let reason: SkipReason
}

struct NoMatchPayload: Codable, Equatable {
    let at: String
}

/// A clip of the Mac's audio was silent and was not sent to Shazam.
struct SilencePayload: Codable, Equatable {
    let at: String
}

struct ErrorPayload: Codable, Equatable {
    let code: String
    let message: String
    let recoverable: Bool
}

struct SummaryPayload: Codable, Equatable {
    let added: Int
    let skipped: Int
    let noMatch: Int
    let durationSeconds: Int
    /// Songs listed in a session without a playlist.
    let found: Int

    enum CodingKeys: String, CodingKey {
        case added
        case skipped
        case noMatch = "no_match"
        case durationSeconds = "duration_seconds"
        case found
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        added = try c.decode(Int.self, forKey: .added)
        skipped = try c.decode(Int.self, forKey: .skipped)
        noMatch = try c.decode(Int.self, forKey: .noMatch)
        durationSeconds = try c.decode(Int.self, forKey: .durationSeconds)
        found = try c.decodeIfPresent(Int.self, forKey: .found) ?? 0
    }
}

enum EngineEvent: Decodable, Equatable {
    case auth(AuthPayload)
    case playlists(PlaylistsPayload)
    case state(StatePayload)
    case scoop(ScoopPayload)
    case found(FoundPayload)
    case skipped(SkippedPayload)
    case noMatch(NoMatchPayload)
    case silence(SilencePayload)
    case error(ErrorPayload)
    case summary(SummaryPayload)
    case unknown(type: String)

    private enum TypeKey: String, CodingKey { case type }

    init(from decoder: Decoder) throws {
        let type = try decoder.container(keyedBy: TypeKey.self).decode(String.self, forKey: .type)
        switch type {
        case "auth": self = .auth(try AuthPayload(from: decoder))
        case "playlists": self = .playlists(try PlaylistsPayload(from: decoder))
        case "state": self = .state(try StatePayload(from: decoder))
        case "scoop": self = .scoop(try ScoopPayload(from: decoder))
        case "found": self = .found(try FoundPayload(from: decoder))
        case "skipped": self = .skipped(try SkippedPayload(from: decoder))
        case "no_match": self = .noMatch(try NoMatchPayload(from: decoder))
        case "silence": self = .silence(try SilencePayload(from: decoder))
        case "error": self = .error(try ErrorPayload(from: decoder))
        case "summary": self = .summary(try SummaryPayload(from: decoder))
        default: self = .unknown(type: type)
        }
    }
}

// MARK: - Commands (app to engine)

/// What a session listens to.
enum AudioSource: String, CaseIterable, Identifiable {
    /// The microphone: music playing in the room.
    case mic
    /// What the Mac itself is playing. Needs macOS 14.2 or later.
    case system

    var id: String { rawValue }

    var label: String {
        switch self {
        case .mic: "Microphone"
        case .system: "Mac Audio"
        }
    }

    var symbol: String {
        switch self {
        case .mic: "mic"
        case .system: "speaker.wave.2"
        }
    }

    /// Recording the Mac's audio uses Core Audio taps, added in macOS 14.2.
    static var systemAvailable: Bool {
        if #available(macOS 14.2, *) { return true }
        return false
    }
}

enum EngineCommand: Equatable {
    case authStatus
    case signIn
    case cancelSignIn
    case signOut
    case listPlaylists
    /// `durationSeconds` nil means no time limit; `playlistID` nil means
    /// list the songs without Spotify. Both are sent as JSON null.
    case start(durationSeconds: Int?, playlistID: String?, source: AudioSource)
    case stop

    private struct Simple: Encodable { let type: String }

    private struct Start: Encodable {
        let durationSeconds: Int?
        let playlistID: String?
        let source: AudioSource

        enum CodingKeys: String, CodingKey {
            case type
            case durationSeconds = "duration_seconds"
            case playlistID = "playlist_id"
            case source
        }

        // Written by hand so nil values are sent as null; the synthesized
        // encoder would leave the keys out, which the engine rejects.
        func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            try container.encode("start", forKey: .type)
            try container.encode(durationSeconds, forKey: .durationSeconds)
            try container.encode(playlistID, forKey: .playlistID)
            try container.encode(source.rawValue, forKey: .source)
        }
    }

    /// One JSON object followed by a newline.
    func jsonLine() throws -> Data {
        let encoder = JSONEncoder()
        var data: Data
        switch self {
        case .authStatus: data = try encoder.encode(Simple(type: "auth_status"))
        case .signIn: data = try encoder.encode(Simple(type: "sign_in"))
        case .cancelSignIn: data = try encoder.encode(Simple(type: "cancel_sign_in"))
        case .signOut: data = try encoder.encode(Simple(type: "sign_out"))
        case .listPlaylists: data = try encoder.encode(Simple(type: "list_playlists"))
        case .stop: data = try encoder.encode(Simple(type: "stop"))
        case let .start(durationSeconds, playlistID, source):
            data = try encoder.encode(Start(durationSeconds: durationSeconds, playlistID: playlistID, source: source))
        }
        data.append(0x0A)
        return data
    }
}
