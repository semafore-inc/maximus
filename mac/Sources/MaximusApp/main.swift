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
// A demo run stays out of the Dock and never takes the keyboard from the app the person is in.
app.setActivationPolicy(options.isDemoRun ? .accessory : .regular)
app.run()
