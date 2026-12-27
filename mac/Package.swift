// swift-tools-version: 6.0
import Foundation
import PackageDescription

// The Rust safety core decides everything, also in the tests, so nothing is built without it.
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
    dependencies: [
        // Installs signed updates. An exact version, because it runs with the app's rights. See RELEASING.md.
        .package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.11.1")
    ] + client,
    targets: [
        // Messages, the session, the bar's words, settings. No screen, input or network code.
        .target(name: "MaximusKit"),
        .target(name: "CMaximusCore"),
        .target(
            name: "MaximusRustCore",
            dependencies: ["MaximusKit", "CMaximusCore"],
            linkerSettings: [.unsafeFlags(["-L\(coreFolder)"]), .linkedLibrary("maximus_core")]
        ),
        // Real screen, microphone, Accessibility and input. Only the app itself uses it: the windows' code and
        // the made-up computer of the tests must never depend on it.
        .target(name: "MaximusSystem", dependencies: ["MaximusKit", "MaximusRustCore"]),
        // The connection to a server: its address, its token, what waits and what is dropped. It names no client library.
        .target(name: "MaximusLink", dependencies: ["MaximusKit"]),
        // Recognises words in a program of its own on this Mac, which it starts and which has none of the app's permissions.
        .target(name: "MaximusHearing", dependencies: ["MaximusKit"]),
        // Signing in to a hosted Maximus: the key of this Mac, the sign-in window, a grant for each session.
        .target(name: "MaximusSignIn", dependencies: ["MaximusKit", "MaximusLink"]),
        .target(name: "MaximusUI", dependencies: ["MaximusKit", "MaximusLink", "MaximusSignIn"]),
        // The guided setup. It asks for permissions only through what the app gives it, so tests use fakes.
        .target(name: "MaximusSetup", dependencies: ["MaximusKit", "MaximusSignIn"]),
        // The only code that names Sparkle.
        .target(name: "MaximusUpdate", dependencies: ["MaximusKit", .product(name: "Sparkle", package: "Sparkle")]),
        .executableTarget(
            name: "MaximusApp",
            dependencies: [
                "MaximusKit", "MaximusSystem", "MaximusLink", "MaximusSignIn", "MaximusUI", "MaximusSetup", "MaximusUpdate", "MaximusHearing",
            ] + (hasClient ? ["MaximusSemafore"] : []),
            swiftSettings: hasClient ? [.define("HAS_CLIENT")] : []),
        // For the tests alone: a made-up computer, and a script that plays the server. Nothing that the app is made of may depend on it.
        .target(name: "MaximusDemo", dependencies: ["MaximusKit", "MaximusRustCore"], path: "Tests/MaximusDemo"),
        .testTarget(name: "MaximusKitTests", dependencies: ["MaximusKit", "MaximusDemo", "MaximusRustCore"]),
        .testTarget(name: "MaximusRustCoreTests", dependencies: ["MaximusRustCore"]),
        // With the windows' code, to check where a drawing ends up on the screen.
        .testTarget(name: "MaximusSystemTests", dependencies: ["MaximusSystem", "MaximusUI", "MaximusDemo"], exclude: ["marks.json"]),
        .testTarget(name: "MaximusHearingTests", dependencies: ["MaximusHearing"], exclude: ["made_up_nemo.py", "made_up_page.py"]),
        .testTarget(name: "MaximusLinkTests", dependencies: ["MaximusLink", "MaximusDemo"]),
        .testTarget(
            name: "MaximusSignInTests",
            dependencies: ["MaximusSignIn", "MaximusLink", "MaximusDemo"] + (hasClient ? ["MaximusSemafore"] : []), exclude: ["Service"],
            swiftSettings: hasClient ? [.define("HAS_CLIENT")] : []),
        .testTarget(name: "MaximusDemoTests", dependencies: ["MaximusDemo", "MaximusRustCore"]),
        .testTarget(name: "MaximusUITests", dependencies: ["MaximusUI", "MaximusLink", "MaximusSignIn", "MaximusDemo", "MaximusRustCore"]),
        .testTarget(name: "MaximusSetupTests", dependencies: ["MaximusSetup", "MaximusSignIn"]),
        .testTarget(name: "MaximusUpdateTests", dependencies: ["MaximusUpdate"]),
        .testTarget(
            name: "MaximusAppTests",
            dependencies: ["MaximusApp", "MaximusSetup", "MaximusLink", "MaximusSignIn", "MaximusDemo", "MaximusRustCore"] + (hasClient ? ["MaximusSemafore"] : []),
            swiftSettings: hasClient ? [.define("HAS_CLIENT")] : []),
    ] + clientTargets,
    swiftLanguageModes: [.v6]
)
