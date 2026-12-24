// swift-tools-version: 6.0
import Foundation
import PackageDescription

// The Rust safety core decides everything, also in the practice window and the tests, so nothing is built without it.
let coreFolder = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent(".core").path
guard FileManager.default.fileExists(atPath: coreFolder + "/libmaximus_core.a") else {
    fatalError("The Rust safety core is missing. Run scripts/build-core.sh first. See mac/README.md.")
}

// The client library that talks to a server is not published yet. Name the folder of its package in this variable to build
// with it. Without it, everything else builds, and the app has no server to connect to.
let clientFolder = Context.environment["MAXIMUS_CLIENT"].flatMap { $0.isEmpty ? nil : $0 }
let hasClient = clientFolder != nil
let client = clientFolder.map { [Package.Dependency.package(name: "semafore-sdk", path: $0)] } ?? []
let clientTargets: [Target] =
    !hasClient
    ? []
    : [
        // The only code that names the client library.
        .target(
            name: "MaximusSemafore",
            dependencies: ["MaximusKit", "MaximusLink", .product(name: "SemaforeClient", package: "semafore-sdk")]),
        .testTarget(
            name: "MaximusSemaforeTests",
            dependencies: ["MaximusSemafore", "MaximusSystem", "MaximusDemo", "MaximusRustCore"],
            exclude: ["Server"]),
    ]

let package = Package(
    name: "Maximus",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "Maximus", targets: ["MaximusApp"])
    ],
    dependencies: client,
    targets: [
        // Messages, the session, the bar's words, settings. No screen, input or network code.
        .target(name: "MaximusKit"),
        .target(name: "CMaximusCore"),
        .target(
            name: "MaximusRustCore",
            dependencies: ["MaximusKit", "CMaximusCore"],
            linkerSettings: [.unsafeFlags(["-L\(coreFolder)"]), .linkedLibrary("maximus_core")]
        ),
        // Real screen, microphone, Accessibility and input. Only the app itself uses it: the practice window and the
        // windows' code must never depend on it.
        .target(name: "MaximusSystem", dependencies: ["MaximusKit", "MaximusRustCore"]),
        // The connection to a server: its address, its token, what waits and what is dropped. It names no client library.
        .target(name: "MaximusLink", dependencies: ["MaximusKit"]),
        // The practice window's world, the script and the fakes.
        .target(name: "MaximusDemo", dependencies: ["MaximusKit", "MaximusRustCore"]),
        .target(name: "MaximusUI", dependencies: ["MaximusKit", "MaximusLink", "MaximusRustCore", "MaximusDemo"]),
        .executableTarget(
            name: "MaximusApp", dependencies: ["MaximusKit", "MaximusSystem", "MaximusLink", "MaximusDemo", "MaximusUI"]
                + (hasClient ? ["MaximusSemafore"] : []),
            swiftSettings: hasClient ? [.define("HAS_CLIENT")] : []),
        .testTarget(name: "MaximusKitTests", dependencies: ["MaximusKit", "MaximusDemo", "MaximusRustCore"]),
        .testTarget(name: "MaximusRustCoreTests", dependencies: ["MaximusRustCore"]),
        .testTarget(name: "MaximusSystemTests", dependencies: ["MaximusSystem", "MaximusDemo"]),
        .testTarget(name: "MaximusLinkTests", dependencies: ["MaximusLink", "MaximusDemo"]),
        .testTarget(name: "MaximusDemoTests", dependencies: ["MaximusDemo", "MaximusRustCore"]),
        .testTarget(name: "MaximusUITests", dependencies: ["MaximusUI", "MaximusLink", "MaximusDemo", "MaximusRustCore"]),
    ] + clientTargets,
    swiftLanguageModes: [.v6]
)
