import AppKit

let options: Options
do {
    options = try Options(Array(CommandLine.arguments.dropFirst()))
} catch {
    print("\(error)\n\(Options.help)")
    exit(2)
}

let app = NSApplication.shared
let delegate = AppDelegate(options: options)
app.delegate = delegate
// macOS never makes a prohibited app the active one, so a demo run cannot take the keyboard from the person's app.
app.setActivationPolicy(options.isDemoRun ? .prohibited : .regular)
app.run()
