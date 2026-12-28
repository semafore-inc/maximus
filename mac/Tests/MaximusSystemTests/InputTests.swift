@preconcurrency import AVFoundation
import Carbon.HIToolbox
import CoreGraphics
import Foundation
import MaximusKit
import Testing

@testable import MaximusSystem

/// Collects steps. No test in this file sends an event to the computer.
final class RecordedEvents: EventPosting, @unchecked Sendable {
    private let lock = NSLock()
    private var all: [InputStep] = []
    var steps: [InputStep] { lock.withLock { all } }
    /// Called on the input queue right after a step, with how many there are now.
    var onPost: (@Sendable (Int) -> Void)?
    func post(_ step: InputStep) {
        let count = lock.withLock {
            all.append(step)
            return all.count
        }
        onPost?(count)
    }
}

struct InputTests {
    let display = CGRect(x: 100, y: 50, width: 2000, height: 1000)

    private func action(_ fields: [String: JSONValue]) throws -> Action {
        let base: [String: JSONValue] = ["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1]
        return try Action(.object(base.merging(fields) { $1 }))
    }

    @Test func pointsCoverTheDisplayAndNeverLeaveIt() {
        #expect(DisplaySpace.point(ScreenPoint(x: 0, y: 0), on: display) == CGPoint(x: 100, y: 50))
        #expect(DisplaySpace.point(ScreenPoint(x: 500, y: 500), on: display) == CGPoint(x: 1100, y: 550))
        #expect(display.contains(DisplaySpace.point(ScreenPoint(x: 1000, y: 1000), on: display)))
        #expect(DisplaySpace.point(CGPoint(x: 1100, y: 550), in: display) == ScreenPoint(x: 500, y: 500))
    }

    @Test func aDoubleClickCountsUp() throws {
        let steps = try InputPlan.steps(for: action(["kind": "double_click", "x": 500, "y": 500]), on: display)
        let counts = steps.compactMap { if case .press(_, _, let clicks) = $0 { clicks } else { nil } }
        #expect(counts == [1, 2])
    }

    @Test func textIsNeverCutInsideACharacter() {
        let text = String(repeating: "a👩‍👩‍👧é", count: 12)
        let pieces = InputPlan.pieces(of: text)
        #expect(pieces.joined() == text)
        #expect(pieces.allSatisfy { $0.utf16.count <= 20 })
    }

    @Test func aLineBreakNeverPressesPlainReturn() {
        let steps = InputPlan.typing("Hi\nthere\r\nyou", keys: .ansi)
        let returns = steps.filter { if case .keyDown(36, _) = $0 { true } else { false } }
        #expect(returns == [.keyDown(36, .maskShift), .keyDown(36, .maskShift)])
        #expect(!steps.contains { $0.typed.contains { $0.isNewline } })
    }

    @Test func chordsNeedOneKnownKey() throws {
        #expect(try InputPlan.chord(["cmd", "s"]).contains(.keyDown(1, .maskCommand)))
        #expect(throws: InputPlanError.self) { try InputPlan.chord(["cmd", "launch"]) }
        #expect(throws: InputPlanError.self) { try InputPlan.chord(["cmd"]) }
        #expect(throws: InputPlanError.self) { try InputPlan.chord(["a", "b"]) }
    }

    @Test func drawingsAreNotInput() {
        #expect(throws: InputPlanError.self) { try InputPlan.steps(for: action(["kind": "note", "text": "x"]), on: display) }
    }

    /// Builds the events and sends none.
    @Test(arguments: [Double.infinity, -.infinity, .nan, 1e300, -1e300]) func noDistanceEndsTheApp(_ far: Double) {
        #expect(OwnEvents.make(.scroll(at: .zero, dx: far, dy: far), source: nil).count == 1)
    }

    @Test func everyEventCarriesMaximussMark() throws {
        let steps: [InputStep] = [
            .press(.left, .zero, clicks: 1), .release(.right, .zero, clicks: 1), .drag(.zero), .scroll(at: .zero, dx: 1, dy: 2),
            .keyDown(1, .maskCommand), .keyUp(1, []), .text("hello"),
        ]
        for step in steps {
            let events = OwnEvents.make(step, source: nil)
            #expect(!events.isEmpty)
            #expect(events.allSatisfy(OwnEvents.isOwn))
        }
        #expect(OwnEvents.make(.wait(milliseconds: 1), source: nil).isEmpty)
    }

    @Test @MainActor func ownInputIsToldApartFromThePersons() throws {
        let own = try #require(OwnEvents.make(.keyDown(1, []), source: nil).first)
        #expect(PersonWatcher.classify(own, last: nil) == .nothing)
        let key = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 1, keyDown: true))
        #expect(PersonWatcher.classify(key, last: nil) == .used(.typing))
        let escape = try #require(CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: true))
        #expect(PersonWatcher.classify(escape, last: nil) == .escape)
        let move = try #require(
            CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: 10, y: 0), mouseButton: .left))
        #expect(PersonWatcher.classify(move, last: CGPoint(x: 9, y: 0)) == .nothing)
        #expect(PersonWatcher.classify(move, last: .zero) == .used(.pointer))
    }

    @Test func nothingIsSentOnceCutReturns() async {
        for trial in 0..<200 {
            let events = RecordedEvents()
            let runner = InputRunner(events: events)
            let steps = (0..<400).map { InputStep.text("\($0)") }
            await withCheckedContinuation { finished in
                runner.run(steps, if: { true }, done: { _, _ in finished.resume() })
                usleep(UInt32(trial))
                runner.cut()
                let atCut = events.steps.count
                usleep(200)
                #expect(events.steps.count == atCut)
            }
        }
    }

    /// Cuts right after the given number of steps. Not from `onPost` itself: the step still holds the lock.
    private func cut(
        _ steps: [InputStep], after count: Int, mayEscape: Bool = true, clickable: Bool = false
    ) async -> [InputStep] {
        let events = RecordedEvents()
        let runner = InputRunner(events: events)
        let retreat = InputRunner.Retreat(
            away: { InputPlan.away(from: $0, on: CGRect(x: 0, y: 0, width: 1000, height: 1000)) }, startIsClickable: clickable,
            mayEscape: { mayEscape })
        events.onPost = { now in if now == count { DispatchQueue.global().async { runner.cut() } } }
        let end = await withCheckedContinuation { finished in
            // The last wait gives the cut time to arrive.
            runner.run(steps, if: { true }, retreat: retreat, done: { end, _ in finished.resume(returning: end) })
        }
        #expect(end == .cut(partial: true))
        let all = events.steps
        runner.cut()
        #expect(events.steps == all, "letting go twice sends nothing more")
        return Array(all.dropFirst(count))
    }

    @Test func aCutPressNeverComesUpOnItsControl() async {
        let place = CGPoint(x: 300, y: 500)
        let left = await cut([.press(.left, place, clicks: 1), .wait(milliseconds: 500), .release(.left, place, clicks: 1)], after: 1)
        let edge = CGPoint(x: 300, y: 0)
        #expect(left == [.drag(edge), .release(.left, edge, clicks: 1), .move(place)])
        let right = await cut([.press(.right, place, clicks: 1), .wait(milliseconds: 500), .release(.right, place, clicks: 1)], after: 1)
        #expect(right == [.rightDrag(edge), .release(.right, edge, clicks: 1), .move(place)])
    }

    @Test func aCutPressEndsWhereNothingTakesIt() {
        let display = CGRect(x: 0, y: 0, width: 1000, height: 1000)
        #expect(InputPlan.away(from: CGPoint(x: 5, y: 10), on: display) == CGPoint(x: 999, y: 300), "out of the menu bar, and not on the Dock")
        #expect(InputPlan.away(from: CGPoint(x: 5, y: 500), on: display) { $0.y == 0 } == CGPoint(x: 999, y: 300), "a hidden app is at the top")
        #expect(InputPlan.away(from: CGPoint(x: 5, y: 500), on: display) { $0.x > 1 } == CGPoint(x: 0, y: 300))
    }

    /// Coming up where it went down is a click.
    @Test(arguments: [1, 7]) func aCutDragThatBeganOnAButtonDoesNotPressIt(_ count: Int) async {
        let start = CGPoint(x: 300, y: 500)
        var steps: [InputStep] = [.press(.left, start, clicks: 1), .wait(milliseconds: 1)]
        for part in 1...12 { steps += [.drag(CGPoint(x: 300 + part, y: 500)), .wait(milliseconds: 1)] }
        steps[count * 2 - 1] = .wait(milliseconds: 500)
        let edge = CGPoint(x: 300, y: 0)
        // Escape could close a dialog, so it is only for a drag that has begun.
        let escape: [InputStep] = count > 1 ? [.keyDown(53, []), .keyUp(53, [])] : []
        #expect(await cut(steps, after: count, clickable: true) == [.drag(edge)] + escape + [.release(.left, edge, clicks: 1), .move(start)])
        #expect(Roles.isClickable("button") && Roles.isClickable("link") && Roles.isClickable("") && !Roles.isClickable("row"))
        for role in ["group", "image", "static text", "dock item", "something new"] { #expect(Roles.isClickable(role), "\(role)") }
    }

    @Test(arguments: [1, 2, 7]) func aCutDragDropsNothing(_ count: Int) async throws {
        let (start, end) = (CGPoint(x: 100, y: 100), CGPoint(x: 700, y: 700))
        var steps: [InputStep] = [.press(.left, start, clicks: 1), .wait(milliseconds: 1)]
        for part in 1...12 {
            let place = CGPoint(x: 100 + 50 * part, y: 100 + 50 * part)
            steps += [.drag(place), .wait(milliseconds: 1)]
        }
        steps.append(.release(.left, end, clicks: 1))
        // A long wait where the cut comes, so that it always arrives in time.
        steps[count * 2 - 1] = .wait(milliseconds: 500)
        let edge = CGPoint(x: 100, y: 0)
        // Before the first move it is still only a press, and coming up where it went down would make it a click.
        let back: [InputStep] =
            count == 1 ? [.drag(edge), .release(.left, edge, clicks: 1), .move(start)] : [.drag(start), .release(.left, start, clicks: 1)]
        let escape: [InputStep] = count == 1 ? [] : [.keyDown(53, []), .keyUp(53, [])]
        #expect(await cut(steps, after: count) == escape + back)
        #expect(await cut(steps, after: count, mayEscape: false) == back, "Escape could close a password window")
    }

    /// Apps only begin a drag after a few points. Before that, Escape would go to a dialog.
    @Test func aTinyMoveIsNotADragYet() async {
        let start = CGPoint(x: 300, y: 500)
        let near: [InputStep] = [.press(.left, start, clicks: 1), .drag(CGPoint(x: 303, y: 500)), .wait(milliseconds: 500), .drag(CGPoint(x: 400, y: 500))]
        let edge = CGPoint(x: 300, y: 0)
        #expect(await cut(near, after: 2) == [.drag(edge), .release(.left, edge, clicks: 1), .move(start)])
    }

    @Test func aDropIsCheckedOnceMore() async {
        let events = RecordedEvents()
        let runner = InputRunner(events: events)
        let end = await withCheckedContinuation { finished in
            runner.run(
                [.press(.left, .zero, clicks: 1), .drag(CGPoint(x: 9, y: 9)), .release(.left, CGPoint(x: 9, y: 9), clicks: 1)], if: { true },
                while: { if case .release = $0 { false } else { true } }, done: { end, _ in finished.resume(returning: end) })
        }
        #expect(end == .cut(partial: true) && events.steps.last == .release(.left, .zero, clicks: 1))
    }

    @Test func heldKeysComeUp() async {
        #expect(await cut([.keyDown(1, .maskCommand), .wait(milliseconds: 500), .keyUp(1, [])], after: 1) == [.keyUp(1, [])])
    }

    @Test func aChangedControlGetsNoInput() async {
        let events = RecordedEvents()
        let runner = InputRunner(events: events)
        let end = await withCheckedContinuation { finished in
            runner.run([.press(.left, .zero, clicks: 1)], if: { false }, done: { end, _ in finished.resume(returning: end) })
        }
        #expect(end == .changed && events.steps.isEmpty)
    }

    @Test func appNamesAreNeverPaths() {
        #expect(InstalledApps.find("../../bin/sh") == nil)
        #expect(InstalledApps.find("") == nil)
        #expect(InstalledApps.find("No Such App 4711") == nil)
    }

    @Test func picturesWithAHiddenAppAreDropped() {
        let privacy = Privacy(leftOut: [1, 20])
        let hidden: Set<String> = ["com.example.bank"]
        #expect(privacy.allows(running: [(20, "com.example.bank"), (30, "com.example.sheet")], hidden: hidden, own: 1))
        #expect(!privacy.allows(running: [(21, "com.example.bank")], hidden: hidden, own: 1), "it opened after the last look")
        #expect(!Privacy(leftOut: []).allows(running: [], hidden: [], own: 1), "Maximus's own windows must be left out")
    }

    @Test func rolesAreTheWordsTheCoreKnows() {
        #expect(Roles.words(role: "AXButton", subrole: "") == "button")
        #expect(Roles.words(role: "AXMenuBarItem", subrole: "") == "menu bar item")
        #expect(Roles.words(role: "AXPopUpButton", subrole: "") == "pop up button")
        #expect(Roles.words(role: "AXCheckBox", subrole: "") == "check box")
        #expect(Roles.words(role: "AXTextField", subrole: "AXSecureTextField") == "secure text field")
        #expect(Roles.words(role: "AXWebArea", subrole: "") == "web area")
    }
}

struct WindowReaderTests {
    @Test func attachmentsAreFoundByTheirNames() {
        for name in ["chart.pdf", "Spring bookings.xlsx", "notes.v2.txt", "photo.jpeg"] { #expect(WindowReader.isFileName(name)) }
        for text in ["Send", "Version 2.0", "Done.", "folder/", "a/b.pdf", ".hidden", ""] { #expect(!WindowReader.isFileName(text)) }
    }
}

struct ReviewTests {
    /// The audio thread is not the main thread, and Swift ends the app when main-actor code runs there.
    @Test func soundIsTakenOffTheMainThread() async throws {
        let format = try #require(AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 1))
        let converter = try #require(SampleConverter(from: format))
        let buffer = try #require(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 4800))
        buffer.frameLength = 4800
        nonisolated(unsafe) let sound = buffer
        let count = await withCheckedContinuation { finished in
            let block = Microphone.tap(converter) { finished.resume(returning: $0.count) }
            nonisolated(unsafe) let tap = block
            DispatchQueue.global().async { tap(sound, AVAudioTime(sampleTime: 0, atRate: 48_000)) }
        }
        #expect(count > 1000)
    }

    @Test func aShortcutPressesTheKeyThatGivesThatLetter() throws {
        // On a French keyboard, A and Q change places.
        let french = KeyLayout(plain: ["a": 12, "q": 0])
        #expect(try InputPlan.chord(["cmd", "a"], on: french).contains(.keyDown(12, .maskCommand)))
        #expect(throws: InputPlanError.unknownKey("1")) { try InputPlan.chord(["cmd", "1"], on: french) }
        let changing = KeyLayout(plain: ["x": 11], withCommand: ["x": 7])
        #expect(try InputPlan.chord(["cmd", "x"], on: changing).contains(.keyDown(7, .maskCommand)))
        #expect(try InputPlan.chord(["x"], on: changing).first == .keyDown(11, []))
    }

    @Test func maximusNeverPressesItsOwnShortcut() {
        for keys in [["ctrl", "space"], ["option", "space"], ["shift", "alt", "space"]] {
            #expect(throws: InputPlanError.self) { try InputPlan.chord(keys) }
        }
        #expect(throws: Never.self) { try InputPlan.chord(["space"]) }
    }

    @Test @MainActor func realLayoutsAreRead() throws {
        let filter = [kTISPropertyInputSourceID as String: "com.apple.keylayout.French"] as CFDictionary
        let list = TISCreateInputSourceList(filter, true)?.takeRetainedValue() as? [TISInputSource]
        // Every Mac has it, whether or not it is turned on. This only reads its description.
        let layout = KeyLayout(try #require(list?.first))
        #expect(layout.code(for: "a", command: true) == 12)
        #expect(layout.code(for: "q", command: false) == 0)
    }

    @Test func typingEndsWhenTheFocusMoves() async {
        let events = RecordedEvents()
        let runner = InputRunner(events: events)
        let steps = (0..<10).map { InputStep.text("\($0)") }
        let end = await withCheckedContinuation { finished in
            runner.run(steps, if: { true }, while: { _ in events.steps.count < 3 }, done: { end, _ in finished.resume(returning: end) })
        }
        #expect(end == .cut(partial: true))
        #expect(events.steps == [.text("0"), .text("1"), .text("2")])
    }

    @Test func addressesAreFoundWhereverTheyAreShown() {
        #expect(WindowReader.isAddress("priya@example.com") && WindowReader.isAddress("Priya <priya@example.com>"))
        #expect(!WindowReader.isAddress("Meet @ noon") && !WindowReader.isAddress("Send"))
    }

    @Test func onlyTheBrowsersOwnPartsAreCalledThat() {
        #expect(BrowserParts.isOwnPart(["AXTextField", "AXGroup", "AXToolbar", "AXWindow"]) == true)
        #expect(BrowserParts.isOwnPart(["AXTextField", "AXToolbar", "AXWebArea", "AXScrollArea", "AXWindow"]) == false)
        #expect(BrowserParts.isOwnPart(["AXGroup", "AXGroup", "AXWindow"]) == nil, "a page that is not readable yet")
        #expect(BrowserParts.isOwnPart(["AXGroup", "AXTabGroup", "AXSplitGroup", "AXWindow"]) == nil, "Safari keeps the page inside its tabs")
        #expect(BrowserParts.isOwnPart(["AXMenuItem", "AXMenu", "AXToolbar", "AXWindow"]) == nil, "a page's own list")
        #expect(BrowserParts.isOwnPart(["AXTextField", "AXToolbar"]) == nil, "its window was not reached")
        for panel in ["AXPopover", "AXSheet", "AXDrawer"] {
            let roles = ["AXTextField", "AXGroup", panel, "AXButton", "AXToolbar", "AXWindow"]
            #expect(BrowserParts.isOwnPart(roles) == nil, "Return in a panel, as for a bookmark, presses its main button")
        }
        #expect(BrowserParts.isBrowser("com.apple.Safari") && !BrowserParts.isBrowser("com.apple.mail") && !BrowserParts.isBrowser(nil))
    }

    /// Makes small folders that look like apps. None of them is ever opened.
    private func folder(_ apps: [(name: String, bundle: String, extra: String?)], program start: Data = Data([0xCF, 0xFA, 0xED, 0xFE])) throws -> String {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("maximus-\(UUID().uuidString)").resolvingSymlinksInPath()
        for app in apps {
            let contents = root.appendingPathComponent("\(app.name).app/Contents")
            try FileManager.default.createDirectory(at: contents.appendingPathComponent("MacOS"), withIntermediateDirectories: true)
            let info = ["CFBundleIdentifier": app.bundle, "CFBundlePackageType": "APPL", "CFBundleExecutable": "run"]
            try PropertyListSerialization.data(fromPropertyList: info, format: .xml, options: 0)
                .write(to: contents.appendingPathComponent("Info.plist"))
            let program = contents.appendingPathComponent("MacOS/run")
            try start.write(to: program)
            try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: program.path)
            if let extra = app.extra {
                let file = contents.appendingPathComponent(extra)
                try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
                try Data().write(to: file)
            }
        }
        return root.path
    }

    @Test func commonAppNamesResolveToTheCheckedBundle() throws {
        let root = try folder([("Google Chrome", "com.google.Chrome", nil)])
        defer { try? FileManager.default.removeItem(atPath: root) }
        #expect(InstalledApps.reading("Chrome", in: [root]).at.bundle == "com.google.Chrome")
        #expect(InstalledApps.reading("Google Chrome.app", in: [root]).at.bundle == "com.google.Chrome")
        #expect(InstalledApps.find("Chrome/../../bin/sh", in: [root]) == nil)
    }

    @Test func onlyTheCheckedAppCanBeOpened() throws {
        let first = try folder([("Notes", "com.example.notes", nil), ("Maximus", "com.example.own", nil)])
        let second = try folder([("Notes", "com.example.other", nil)])
        defer { for path in [first, second] { try? FileManager.default.removeItem(atPath: path) } }
        let seen = InstalledApps.reading("notes", in: [first])
        #expect(seen.at == Place(found: true, app: "Notes", bundle: "com.example.notes"))
        #expect(InstalledApps.checked("com.example.notes", expecting: seen, in: [first])?.path == first + "/Notes.app")
        #expect(InstalledApps.checked("com.example.other", expecting: seen, in: [first]) == nil, "the core judged another app")
        #expect(InstalledApps.checked(nil, expecting: seen, in: [first]) == nil, "the core named no bundle")
        #expect(InstalledApps.checked("com.example.notes", expecting: nil, in: [first]) == nil, "it was never checked")
        try FileManager.default.removeItem(atPath: first + "/Notes.app")
        try FileManager.default.copyItem(atPath: second + "/Notes.app", toPath: first + "/Notes.app")
        #expect(InstalledApps.checked("com.example.notes", expecting: seen, in: [first]) == nil, "another app is there now")
        let own = InstalledApps.reading("Maximus", in: [first], own: "com.example.own")
        #expect(own.at.own && InstalledApps.checked("com.example.own", expecting: own, in: [first]) == nil)
    }

    @Test func scriptsDocumentsAndLinksOutsideAreNotApps() throws {
        let root = try folder([
            ("Script", "com.example.script", "Resources/Scripts/main.scpt"), ("Workflow", "com.example.flow", "document.wflow"),
            ("Wrapped", "com.example.wrapped", "Resources/script"),
        ])
        let outside = try folder([("Tool", "com.example.tool", nil)])
        let shell = try folder([("Shell", "com.example.shell", nil)], program: Data("#!/bin/sh\n".utf8))
        defer { for path in [root, outside, shell] { try? FileManager.default.removeItem(atPath: path) } }
        try FileManager.default.createSymbolicLink(atPath: root + "/Tool.app", withDestinationPath: outside + "/Tool.app")
        try Data().write(to: URL(fileURLWithPath: root + "/Letter.pdf"))
        try Data().write(to: URL(fileURLWithPath: root + "/Plain.app"))
        #expect(InstalledApps.reading("Shell", in: [shell]) == .nothing)
        for name in ["Script", "Workflow", "Wrapped", "Tool", "Letter", "Letter.pdf", "Plain"] {
            #expect(InstalledApps.reading(name, in: [root]) == .nothing, "\(name)")
        }
    }

    @Test func realAppsAreFoundWithoutOpeningThem() {
        #expect(InstalledApps.reading("Calculator").at.bundle == "com.apple.calculator")
        #expect(InstalledApps.reading("Safari").at.bundle == "com.apple.Safari")
    }

    @Test func whatCouldNotBeReadIsNotCalledSafe() { #expect(ControlReading.nothing.at.secure == nil) }
}
