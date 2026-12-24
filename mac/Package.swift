// swift-tools-version: 6.0
import Foundation
import PackageDescription

// The Rust safety core is linked only when `scripts/build-core.sh` has put it in `.core/`.
// Without it everything builds, but the app can only run its practice demo.
let coreFolder = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent(".core").path
let hasRustCore = FileManager.default.fileExists(atPath: coreFolder + "/libmaximus_core.a")

let package = Package(
    name: "Maximus",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "Maximus", targets: ["MaximusApp"])
    ],
    targets: [
        // Messages, the session, the bar's words, settings. No screen, input or network code.
        .target(name: "MaximusKit"),
        // A small Swift core for tests and the demo. It can never reach real input.
        .target(name: "MaximusStandIn", dependencies: ["MaximusKit"]),
        .target(name: "CMaximusCore"),
        .target(
            name: "MaximusRustCore",
            dependencies: ["MaximusKit", "CMaximusCore"],
            swiftSettings: hasRustCore ? [.define("MAXIMUS_RUST_CORE")] : [],
            linkerSettings: hasRustCore ? [.unsafeFlags(["-L\(coreFolder)"]), .linkedLibrary("maximus_core")] : []
        ),
        // Real screen, microphone, Accessibility and input.
        .target(name: "MaximusSystem", dependencies: ["MaximusKit", "MaximusRustCore"]),
        // The practice window's world, the script and the fakes.
        .target(name: "MaximusDemo", dependencies: ["MaximusKit", "MaximusStandIn"]),
        .target(name: "MaximusUI", dependencies: ["MaximusKit", "MaximusDemo"]),
        .executableTarget(
            name: "MaximusApp",
            dependencies: ["MaximusKit", "MaximusStandIn", "MaximusRustCore", "MaximusSystem", "MaximusDemo", "MaximusUI"]
        ),
        .testTarget(name: "MaximusKitTests", dependencies: ["MaximusKit", "MaximusStandIn", "MaximusDemo", "MaximusRustCore"]),
        .testTarget(name: "MaximusStandInTests", dependencies: ["MaximusStandIn", "MaximusRustCore"]),
        .testTarget(name: "MaximusSystemTests", dependencies: ["MaximusSystem"]),
        .testTarget(name: "MaximusDemoTests", dependencies: ["MaximusDemo", "MaximusStandIn"]),
        .testTarget(name: "MaximusUITests", dependencies: ["MaximusUI", "MaximusDemo", "MaximusStandIn"]),
    ],
    swiftLanguageModes: [.v6]
)
