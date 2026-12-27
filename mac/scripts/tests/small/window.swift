import AppKit

// A made-up window of another app, for the test of marks on GitHub. It does what its input says, and tells where its controls
// really are, counted by AppKit and not by Accessibility: "name x y width height", from the upper left of the main display.

final class Button: NSButton {
    convenience init(_ name: String, _ frame: NSRect) {
        self.init(frame: frame)
        title = name
        isBordered = false
        wantsLayer = true
        layer?.backgroundColor = NSColor.systemTeal.cgColor
    }
}

final class Flipped: NSView { override var isFlipped: Bool { true } }

@MainActor final class Maker: NSObject, NSApplicationDelegate {
    let window = NSWindow(contentRect: NSRect(x: 120, y: 160, width: 620, height: 420), styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
    let list = NSScrollView(frame: NSRect(x: 320, y: 20, width: 280, height: 300))
    var buttons: [Button] = []

    func applicationDidFinishLaunching(_: Notification) {
        window.title = "Made up"
        window.collectionBehavior = [.fullScreenPrimary]
        let content = NSView(frame: NSRect(x: 0, y: 0, width: 620, height: 420))
        for (index, name) in ["Save", "Send", "Print", "Share", "Archive", "Reply"].enumerated() {
            buttons.append(Button(name, NSRect(x: 20 + 100 * (index % 3), y: 360 - 40 * (index / 3), width: 80, height: 24)))
        }
        let inside = Flipped(frame: NSRect(x: 0, y: 0, width: 260, height: 900))
        let rows = (1...30).map { Button("Letter \($0)", NSRect(x: 10, y: 30 * ($0 - 1) + 4, width: 200, height: 22)) }
        rows.forEach(inside.addSubview)
        list.documentView = inside
        buttons.forEach(content.addSubview)
        content.addSubview(list)
        buttons += rows
        window.contentView = content
        window.isReleasedWhenClosed = false
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        FileHandle.standardInput.readabilityHandler = { file in
            let data = file.availableData
            guard !data.isEmpty else { exit(0) }
            let lines = String(decoding: data, as: UTF8.self).split(separator: "\n").map(String.init)
            Task { @MainActor in lines.forEach(self.obey) }
        }
        say("ready")
    }

    func obey(_ line: String) {
        let words = line.split(separator: " ").map(String.init)
        let numbers = words.dropFirst().compactMap(Double.init)
        switch words.first {
        case "move": window.setFrameOrigin(NSPoint(x: window.frame.minX + numbers[0], y: window.frame.minY - numbers[1]))
        case "scroll":
            list.contentView.scroll(to: NSPoint(x: 0, y: numbers[0]))
            list.reflectScrolledClipView(list.contentView)
        case "full": window.toggleFullScreen(nil)
        case "close": window.close()
        case "where":
            let top = NSScreen.screens[0].frame.maxY
            for button in buttons {
                var shown = button.convert(button.bounds, to: nil)
                if button.isDescendant(of: list) { shown = shown.intersection(list.contentView.convert(list.contentView.bounds, to: nil)) }
                let place = window.convertToScreen(shown)
                if !shown.isNull, shown.height > 1 { say("\(button.title.replacingOccurrences(of: " ", with: "_")) \(place.minX) \(top - place.maxY) \(place.width) \(place.height)") }
            }
            say("end")
        default: say("unknown")
        }
    }

    func say(_ words: String) { FileHandle.standardOutput.write(Data((words + "\n").utf8)) }
}

@main struct Main {
    @MainActor static func main() {
        let app = NSApplication.shared, maker = Maker()
        app.setActivationPolicy(.regular)
        app.delegate = maker
        withExtendedLifetime(maker) { app.run() }
    }
}
