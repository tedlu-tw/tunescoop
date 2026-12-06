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
    ]
)
