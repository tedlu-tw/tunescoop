import Foundation

/// A version like 0.1.2. Tags may start with "v". Missing parts count as 0,
/// so 0.2 equals 0.2.0.
struct AppVersion: Comparable, CustomStringConvertible {
    let parts: [Int]

    init?(_ text: String) {
        var text = text.trimmingCharacters(in: .whitespaces)
        if text.hasPrefix("v") || text.hasPrefix("V") { text.removeFirst() }
        let parts = text.split(separator: ".", omittingEmptySubsequences: false).map { Int($0) }
        guard !parts.isEmpty, parts.allSatisfy({ $0 != nil && $0! >= 0 }) else { return nil }
        self.parts = parts.map { $0! }
    }

    var description: String { parts.map(String.init).joined(separator: ".") }

    static func < (lhs: AppVersion, rhs: AppVersion) -> Bool {
        let count = max(lhs.parts.count, rhs.parts.count)
        for i in 0..<count {
            let a = i < lhs.parts.count ? lhs.parts[i] : 0
            let b = i < rhs.parts.count ? rhs.parts[i] : 0
            if a != b { return a < b }
        }
        return false
    }

    static func == (lhs: AppVersion, rhs: AppVersion) -> Bool {
        !(lhs < rhs) && !(rhs < lhs)
    }
}

/// A newer release than the running app.
struct AvailableUpdate: Equatable {
    let version: String
    let pageURL: URL
}

/// Asks GitHub for the latest release of Tunescoop.
///
/// The repository comes from the Info.plist key TunescoopUpdateRepo
/// ("owner/name"), set by packaging/build_app.sh. Without it, or without a
/// version in the Info.plist (a development run), there is nothing to check.
/// The request carries no information about the person; GitHub sees the IP
/// address and the app's user agent.
struct UpdateChecker {
    let repository: String?
    let currentVersion: AppVersion?
    var session: URLSession = .shared

    init(bundle: Bundle = .main) {
        let repo = bundle.object(forInfoDictionaryKey: "TunescoopUpdateRepo") as? String
        repository = repo.flatMap { $0.contains("/") ? $0 : nil }
        currentVersion = (bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String)
            .flatMap(AppVersion.init)
    }

    init(repository: String?, currentVersion: AppVersion?) {
        self.repository = repository
        self.currentVersion = currentVersion
    }

    var canCheck: Bool { repository != nil && currentVersion != nil }

    enum CheckError: LocalizedError {
        case notConfigured
        case badResponse(Int)
        case badTag(String)

        var errorDescription: String? {
            switch self {
            case .notConfigured: "This copy of Tunescoop has no release to check against."
            case let .badResponse(status): "GitHub answered with status \(status)."
            case let .badTag(tag): "The latest release has an unexpected version, \(tag)."
            }
        }
    }

    private struct Release: Decodable {
        let tagName: String
        let htmlURL: URL

        enum CodingKeys: String, CodingKey {
            case tagName = "tag_name"
            case htmlURL = "html_url"
        }
    }

    /// The latest release if it is newer than this app, else nil.
    func check() async throws -> AvailableUpdate? {
        guard let repository, let currentVersion else { throw CheckError.notConfigured }
        let url = URL(string: "https://api.github.com/repos/\(repository)/releases/latest")!
        var request = URLRequest(url: url, timeoutInterval: 20)
        request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        request.setValue("Tunescoop/\(currentVersion)", forHTTPHeaderField: "User-Agent")
        let (data, response) = try await session.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200 else { throw CheckError.badResponse(status) }
        return try Self.update(from: data, current: currentVersion)
    }

    /// Reads GitHub's latest-release JSON; nil unless it is newer than `current`.
    static func update(from data: Data, current: AppVersion) throws -> AvailableUpdate? {
        let release = try JSONDecoder().decode(Release.self, from: data)
        guard let latest = AppVersion(release.tagName) else { throw CheckError.badTag(release.tagName) }
        guard current < latest else { return nil }
        return AvailableUpdate(version: latest.description, pageURL: release.htmlURL)
    }
}
