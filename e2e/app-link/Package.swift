// swift-tools-version: 6.0
import PackageDescription

// The app's own code for its connection, without the app: no window, no Keychain, no screen, no input. The folders in
// Sources are links into mac/, so nothing is copied, and a change there is tested here.
//
// MAXIMUS_CLIENT names the folder of the client library's package, as for the app.
let client = Context.environment["MAXIMUS_CLIENT"].flatMap { $0.isEmpty ? nil : $0 } ?? "../.build/client"

let package = Package(
    name: "AppLink",
    platforms: [.macOS(.v14)],
    dependencies: [.package(name: "semafore-sdk", path: client)],
    targets: [
        .target(name: "MaximusKit"),
        .target(name: "MaximusLink", dependencies: ["MaximusKit"]),
        .target(name: "MaximusSignIn", dependencies: ["MaximusKit", "MaximusLink"]),
        .target(
            name: "MaximusSemafore",
            dependencies: ["MaximusKit", "MaximusLink", .product(name: "SemaforeClient", package: "semafore-sdk")]),
        .executableTarget(name: "AppLink", dependencies: ["MaximusKit", "MaximusLink", "MaximusSignIn", "MaximusSemafore"]),
    ],
    swiftLanguageModes: [.v6]
)
