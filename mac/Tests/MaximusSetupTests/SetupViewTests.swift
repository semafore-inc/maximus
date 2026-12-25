import AppKit
import MaximusKit
import SwiftUI
import Testing

@testable import MaximusSetup

/// None of these show a window.
@MainActor @Suite(.serialized) struct SetupViewTests {
    @Test func everyPageDrawsInLightAndDarkAndWithLargerText() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("maximus-setup-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: folder) }
        let names = SetupPictures.save(to: folder)
        #expect(names.count == SetupPictures.scenes.count * 3)
        #expect(Set(SetupPictures.scenes.map(\.step)) == Set(SetupStep.allCases), "no page is left out")
        let different = try Set(names.map { try Data(contentsOf: folder.appendingPathComponent($0)) })
        #expect(different.count == names.count, "every one looks different")
    }

    @Test func reopeningPassesThePathAsAnArgument() throws {
        let script = Process(), out = Pipe()
        script.executableURL = URL(fileURLWithPath: "/bin/sh")
        // The same way of passing, with "echo" for "open" and a process that has ended.
        let harmless = Reopening.script.replacingOccurrences(of: "/usr/bin/open", with: "/bin/echo")
        #expect(harmless != Reopening.script)
        script.arguments = ["-c", harmless, "sh", "999999", "/tmp/a \"b\" $(id) `id`; id.app"]
        script.standardOutput = out
        try script.run()
        script.waitUntilExit()
        let said = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        #expect(said == "/tmp/a \"b\" $(id) `id`; id.app\n")
    }

    @Test func bothWindowsCanBeSeenDuringAnExercise() {
        for area in [NSRect(x: 0, y: 0, width: 1470, height: 900), NSRect(x: 100, y: 50, width: 2560, height: 1400)] {
            let (setup, other) = SetupWindow.beside(NSSize(width: 800, height: 620), NSSize(width: 860, height: 640), in: area)
            #expect(area.contains(setup) && area.contains(other))
            #expect(setup.intersection(other).width <= max(0, 720 + 860 - area.width), "no more than has to be")
            #expect(setup.minX < other.minX)
        }
    }

    /// Types into a window that is never shown.
    private func keyboard(on scene: String) throws -> (model: SetupModel, press: (UInt16, String) throws -> Void) {
        let scene = try #require(SetupPictures.scenes.first { $0.name == scene })
        let model = SetupPictures.model(scene, size: .standard)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 800, height: 620), styleMask: .borderless, backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        let view = NSHostingView(rootView: SetupView(model: model))
        window.contentView = view
        view.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        window.makeFirstResponder(view)
        return (model, { code, text in
            for kind in [NSEvent.EventType.keyDown, .keyUp] {
                let event = try #require(NSEvent.keyEvent(
                    with: kind, location: .zero, modifierFlags: [], timestamp: 0, windowNumber: window.windowNumber, context: nil,
                    characters: text, charactersIgnoringModifiers: text, isARepeat: false, keyCode: code))
                window.sendEvent(event)
            }
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        })
    }

    /// Tab must reach every button, whatever is chosen under Keyboard in System Settings.
    @Test func theKeyboardReachesTheButtonsAndSpacePressesThem() throws {
        let (model, press) = try keyboard(on: "hidden-apps")
        // Past the steps at the side.
        for _ in SetupStep.allCases { try press(48, "\t") }
        for _ in 0..<3 {
            try press(48, "\t")
            try press(49, " ")
        }
        #expect(model.apps.map(\.isHidden) == [false, false, true], "each tick box once")
        try press(48, "\t")
        // Past "Hide another open app...".
        try press(48, "\t")
        try press(49, " ")
        #expect(model.step == .server, "Back")
    }

    @Test func aPageOpenedWithTheKeyboardCanBeUsedWithIt() throws {
        let (model, press) = try keyboard(on: "server-later")
        for _ in 0..<8 { try press(48, "\t") }
        try press(49, " ")
        #expect(model.step == .hiddenApps)
        // Past the two steps that follow it at the side.
        for _ in 0..<3 { try press(48, "\t") }
        try press(49, " ")
        #expect(model.apps.first?.isHidden == false)
    }
}
