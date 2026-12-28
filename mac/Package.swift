// swift-tools-version: 6.0
import Foundation
import PackageDescription

// The Rust safety core decides everything, also in the tests, so nothing is built without it.
let coreFolder = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent(".core").path
guard FileManager.default.fileExists(atPath: coreFolder + "/libmaximus_core.a") else {
    fatalError("The Rust safety core is missing. Run scripts/build-core.sh first. See mac/README.md.")
}

// The client library that connects the app to its server. ITS SWIFT PART IS NOT PUBLISHED YET. Once it is, this line is all
// that has to change, for example to: "0.2.0". See "When the client library is published" in RELEASING.md.
let publishedClient: Version? = nil
// Until then, name the folder of its package in this variable. It also takes the place of a published one. With neither,
// everything else builds, and the app cannot connect.
let clientFolder = Context.environment["MAXIMUS_CLIENT"].flatMap { $0.isEmpty ? nil : $0 }
let hasClient = clientFolder != nil || publishedClient != nil
let client: [Package.Dependency] =
    if let clientFolder {
        [.package(name: "semafore-sdk", path: clientFolder)]
    } else if let publishedClient {
        [.package(url: "https://github.com/semafore-inc/semafore-sdk", exact: publishedClient)]
    } else {
        []
    }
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

// Only what is built with the client library. The parts have types of their own, because the Swift of the command line tools
// gives up on one long expression.
let withClient: [Target.Dependency] = hasClient ? ["MaximusSemafore"] : []
let clientSettings: [SwiftSetting] = hasClient ? [.define("HAS_CLIENT")] : []

let targets: [Target] = [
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
    // Starts a program that has none of the app's permissions, and that ends when the app does.
    .target(name: "MaximusChild"),
    // Recognises words in a program of its own on this Mac.
    .target(name: "MaximusHearing", dependencies: ["MaximusKit", "MaximusChild"]),
    // The live server that comes inside the app, and the key for its model.
    .target(name: "MaximusServer", dependencies: ["MaximusKit", "MaximusLink", "MaximusChild"]),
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
            "MaximusServer",
        ] + withClient,
        swiftSettings: clientSettings),
]

let testTargets: [Target] = [
    // For the tests alone: a made-up computer, and a script that plays the server. Nothing that the app is made of may depend on it.
    .target(name: "MaximusDemo", dependencies: ["MaximusKit", "MaximusLink", "MaximusRustCore"], path: "Tests/MaximusDemo"),
    .testTarget(name: "MaximusKitTests", dependencies: ["MaximusKit", "MaximusDemo", "MaximusRustCore"]),
    .testTarget(name: "MaximusRustCoreTests", dependencies: ["MaximusRustCore"]),
    .testTarget(name: "MaximusSystemTests", dependencies: ["MaximusSystem", "MaximusDemo"]),
    .testTarget(name: "MaximusServerTests", dependencies: ["MaximusServer"], exclude: ["made_up_server.py"]),
    .testTarget(name: "MaximusHearingTests", dependencies: ["MaximusHearing", "MaximusChild"], exclude: ["made_up_nemo.py", "made_up_page.py"]),
    .testTarget(name: "MaximusLinkTests", dependencies: ["MaximusLink", "MaximusDemo"]),
    .testTarget(
        name: "MaximusSignInTests",
        dependencies: ["MaximusSignIn", "MaximusLink", "MaximusDemo"] + withClient, exclude: ["Service"],
        swiftSettings: clientSettings),
    .testTarget(name: "MaximusDemoTests", dependencies: ["MaximusDemo", "MaximusRustCore"]),
    .testTarget(name: "MaximusUITests", dependencies: ["MaximusUI", "MaximusLink", "MaximusSignIn", "MaximusDemo", "MaximusRustCore"]),
    .testTarget(name: "MaximusSetupTests", dependencies: ["MaximusSetup", "MaximusLink", "MaximusSignIn", "MaximusDemo"]),
    .testTarget(name: "MaximusUpdateTests", dependencies: ["MaximusUpdate"]),
    .testTarget(
        name: "MaximusAppTests",
        dependencies: ["MaximusApp", "MaximusSetup", "MaximusLink", "MaximusSignIn", "MaximusDemo", "MaximusRustCore"] + withClient,
        swiftSettings: clientSettings),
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
    targets: targets + testTargets + clientTargets,
    swiftLanguageModes: [.v6]
)
