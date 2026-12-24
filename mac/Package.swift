// swift-tools-version: 6.0
import Foundation
import PackageDescription

// The Rust safety core decides everything, also in the practice window and the tests, so nothing is built without it.
let coreFolder = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent(".core").path
guard FileManager.default.fileExists(atPath: coreFolder + "/libmaximus_core.a") else {
    fatalError("The Rust safety core is missing. Run scripts/build-core.sh first. See mac/README.md.")
}

let package = Package(
    name: "Maximus",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "Maximus", targets: ["MaximusApp"])
    ],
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
        // The practice window's world, the script and the fakes.
        .target(name: "MaximusDemo", dependencies: ["MaximusKit", "MaximusRustCore"]),
        .target(name: "MaximusUI", dependencies: ["MaximusKit", "MaximusRustCore", "MaximusDemo"]),
        .executableTarget(
            name: "MaximusApp", dependencies: ["MaximusKit", "MaximusSystem", "MaximusDemo", "MaximusUI"]),
        .testTarget(name: "MaximusKitTests", dependencies: ["MaximusKit", "MaximusDemo", "MaximusRustCore"]),
        .testTarget(name: "MaximusRustCoreTests", dependencies: ["MaximusRustCore"]),
        .testTarget(name: "MaximusSystemTests", dependencies: ["MaximusSystem", "MaximusDemo"]),
        .testTarget(name: "MaximusDemoTests", dependencies: ["MaximusDemo", "MaximusRustCore"]),
        .testTarget(name: "MaximusUITests", dependencies: ["MaximusUI", "MaximusDemo", "MaximusRustCore"]),
    ],
    swiftLanguageModes: [.v6]
)
