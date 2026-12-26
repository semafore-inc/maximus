import AppKit

// The app has no options. Without this, a wrong word would open it and make it look at the screen. macOS and Xcode add words of
// their own, such as -NSDocumentRevisionsDebugMode.
if let word = CommandLine.arguments.dropFirst().first(where: { $0.hasPrefix("--") }) {
    print("Maximus does not know the option \(word)")
    exit(2)
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
