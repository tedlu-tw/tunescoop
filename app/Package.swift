// swift-tools-version:5.10
import PackageDescription

let package = Package(
    name: "Tunescoop",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(
            name: "Tunescoop",
            path: "Sources/Tunescoop"
        ),
        // Records the Mac's audio for the engine; see its main.swift.
        .executableTarget(
            name: "TunescoopSystemAudio",
            path: "Sources/TunescoopSystemAudio"
        ),
    ]
)
