import Foundation

/// Which Spotify app (client ID) the engine signs in with.
///
/// Packaged builds carry a client ID in Info.plist; development runs read
/// it from the repo's .env. A person can instead enter the client ID of a
/// Spotify app they created themselves. That one is kept in UserDefaults
/// and wins over the others.
enum SpotifyAppSettings {
    static let dashboardURL = URL(string: "https://developer.spotify.com/dashboard")!
    static let defaultRedirectURI = "http://127.0.0.1:8888/callback"

    private static let ownClientIDKey = "spotifyClientID"

    /// The client ID of the person's own Spotify app, if they entered one.
    static var ownClientID: String? {
        get {
            UserDefaults.standard.string(forKey: ownClientIDKey).flatMap(normalized)
        }
        set {
            if let newValue {
                UserDefaults.standard.set(newValue, forKey: ownClientIDKey)
            } else {
                UserDefaults.standard.removeObject(forKey: ownClientIDKey)
            }
        }
    }

    /// The redirect URI the engine listens on; a Spotify app must list it.
    static var redirectURI: String {
        let value = Bundle.main.object(forInfoDictionaryKey: "TunescoopSpotifyRedirectURI") as? String
        return value.flatMap { $0.isEmpty ? nil : $0 } ?? defaultRedirectURI
    }

    /// The client ID in canonical form, or nil if `text` is not one.
    /// Spotify client IDs are 32 hexadecimal characters.
    static func normalized(_ text: String) -> String? {
        let id = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return id.count == 32 && id.allSatisfy(\.isHexDigit) ? id : nil
    }
}
