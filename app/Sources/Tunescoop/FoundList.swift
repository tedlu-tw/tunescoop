import Foundation

struct Scoop: Identifiable, Equatable {
    let id = UUID()
    let title: String
    let artist: String
    let coverURL: URL?
    /// The track added to the playlist; nil for a song only listed.
    var spotifyURI: String?
    /// A listed song's details, for adding it to a playlist later.
    var track: TrackRef?
    /// Why adding it later did not add it ("Already in playlist", ...).
    var note: String?
    /// Adding it later failed with an error and can be tried again.
    var canRetry = false

    var wasAdded: Bool { spotifyURI != nil }
    /// A listed song that can still be added to a playlist.
    var canBeAdded: Bool { !wasAdded && track != nil && (note == nil || canRetry) }
}

/// The songs found by the last list-only session, kept in a file so they
/// can still be added to a playlist after Tunescoop quits.
///
/// The file is ~/Library/Application Support/Tunescoop/found-songs.json,
/// readable only by the person. It holds the songs as the popover shows
/// them, newest first, and is removed when a session that adds songs to
/// Spotify starts or when the list is cleared.
struct FoundListStore {
    let url: URL

    init(url: URL) {
        self.url = url
    }

    init() {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        url = support.appendingPathComponent("Tunescoop", isDirectory: true)
            .appendingPathComponent("found-songs.json")
    }

    private static let version = 1

    private struct Song: Codable {
        let title: String
        let artist: String
        let coverURL: URL?
        let spotifyURI: String?
        let track: TrackRef?
        let note: String?
        let canRetry: Bool

        enum CodingKeys: String, CodingKey {
            case title
            case artist
            case coverURL = "cover_url"
            case spotifyURI = "spotify_uri"
            case track
            case note
            case canRetry = "can_retry"
        }
    }

    private struct File: Codable {
        let version: Int
        let songs: [Song]
    }

    /// The saved songs; empty when there is no file. A file that cannot be
    /// read, or was written by a newer Tunescoop, counts as no file.
    func load() -> [Scoop] {
        guard let data = try? Data(contentsOf: url),
              let file = try? JSONDecoder().decode(File.self, from: data),
              file.version == Self.version
        else { return [] }
        return file.songs.map {
            Scoop(
                title: $0.title,
                artist: $0.artist,
                coverURL: $0.coverURL,
                spotifyURI: $0.spotifyURI,
                track: $0.track,
                note: $0.note,
                canRetry: $0.canRetry
            )
        }
    }

    /// Replaces the file; an empty list removes it.
    func save(_ scoops: [Scoop]) throws {
        guard !scoops.isEmpty else { return try clear() }
        let songs = scoops.map {
            Song(
                title: $0.title,
                artist: $0.artist,
                coverURL: $0.coverURL,
                spotifyURI: $0.spotifyURI,
                track: $0.track,
                note: $0.note,
                canRetry: $0.canRetry
            )
        }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        let data = try encoder.encode(File(version: Self.version, songs: songs))
        let folder = url.deletingLastPathComponent()
        try FileManager.default.createDirectory(
            at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]
        )
        try data.write(to: url, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
    }

    func clear() throws {
        do {
            try FileManager.default.removeItem(at: url)
        } catch CocoaError.fileNoSuchFile {
            // Nothing saved.
        }
    }

    var exists: Bool { FileManager.default.fileExists(atPath: url.path) }
}
