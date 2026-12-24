import CoreGraphics
import Foundation
import MaximusDemo
import MaximusKit
import MaximusRustCore
import Testing

@testable import MaximusSystem

/// The answers that macOS would give, which a test can change at any moment.
final class FakeMac: @unchecked Sendable {
    private let lock = NSLock()
    private var state = State()
    struct State {
        var reading = ControlReading(at: Place(found: true, label: "Notes", role: "text area", secure: false, app: "Notes", bundle: "com.example.notes"))
        var isSecureInputOn = false
        /// Nothing when the app does not say.
        var focus: Int? = 1
        var app: URL?
        var openError: (any Error)?
        var opened: [URL] = []
        var putBack: [CGPoint] = []
        /// When set, the app only finishes opening when the test calls this.
        var holdsOpening = false
        var finishOpening: (@Sendable () -> Void)?
    }
    var now: State { lock.withLock { state } }
    func change(_ change: @Sendable (inout State) -> Void) { lock.withLock { change(&state) } }

    var surroundings: Surroundings {
        Surroundings(
            isSecureInputOn: { self.now.isSecureInputOn }, read: { _, _ in self.now.reading },
            holdFocus: {
                Surroundings.focusCheck({ if let focus = self.now.focus { focus } else { throw NoAnswer() } }, isSame: ==)
            },
            pointer: { CGPoint(x: 7, y: 9) }, putPointerBack: { point in self.change { $0.putBack.append(point) } },
            findApp: { _, _ in self.now.app },
            openApp: { url, done in
                self.change { $0.opened.append(url) }
                let error = self.now.openError
                if self.now.holdsOpening { self.change { $0.finishOpening = { done(error) } } } else { done(error) }
            })
    }
}

/// `RealInput` with a list in place of the computer's events. It cannot be given the real ones here: they need the
/// permit that only the live mode has.
@MainActor struct RealInputTests {
    let mac = FakeMac()
    let events = RecordedEvents()
    let input: RealInput

    init() {
        input = RealInput(events: events, around: mac.surroundings) { $0 == 1 ? CGRect(x: 0, y: 0, width: 1000, height: 1000) : nil }
    }

    private func act(_ fields: [String: JSONValue], expecting: ControlReading? = nil) async throws -> Outcome {
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1].merging(fields) { $1 }))
        let expected = expecting ?? mac.now.reading
        return await withCheckedContinuation { done in input.perform(action, expecting: expected) { done.resume(returning: $0) } }
    }
    private let click: [String: JSONValue] = ["kind": "click", "x": 500, "y": 500]

    @Test func aClickLandsAndThePointerGoesBack() async throws {
        #expect(try await act(click) == .done)
        let place = CGPoint(x: 500, y: 500)
        #expect(events.steps == [.press(.left, place, clicks: 1), .release(.left, place, clicks: 1)])
        #expect(mac.now.putBack == [CGPoint(x: 7, y: 9)])
    }

    @Test func everyKindOfInputIsCarriedOut() async throws {
        #expect(try await act(["kind": "right_click", "x": 1, "y": 1]) == .done)
        #expect(try await act(["kind": "drag", "x": 0, "y": 0, "x2": 100, "y2": 100]) == .done)
        #expect(try await act(["kind": "scroll", "x": 5, "y": 5, "dx": 0, "dy": 100]) == .done)
        #expect(events.steps.last == .scroll(at: CGPoint(x: 5, y: 5), dx: 0, dy: 100))
        #expect(try await act(["kind": "type", "text": "Hello"]) == .done)
        #expect(events.steps.last == .text("Hello"))
        #expect(try await act(["kind": "key", "keys": ["left"]]) == .done)
        #expect(events.steps.last == .keyUp(123, []))
        #expect(mac.now.putBack.count == 3, "typing leaves the pointer alone")
    }

    @Test func nothingIsSentWhenItCannotOrMayNotBe() async throws {
        let notes = mac.now.reading
        #expect(try await act(click.merging(["display": 2]) { $1 }) == .failed("that display is gone"))
        #expect(try await act(click, expecting: .nothing) == .failed("not checked"))
        if case .failed(let why) = try await act(["kind": "key", "keys": ["cmd", "launch"]]) { #expect(why.contains("not possible")) } else { Issue.record("an unknown key") }
        mac.change { $0.reading = ControlReading(at: Place(found: true, label: "Send", role: "button", secure: false, app: "Mail")) }
        #expect(try await act(click, expecting: notes) == .failed("the control changed"))
        mac.change { $0.reading = ControlReading(at: Place(found: true, label: "Yes, go ahead", role: "button", secure: false, app: "Maximus", own: true)) }
        #expect(try await act(click) == .failed("the control changed"), "its own windows, even if the core had agreed")
        mac.change { $0.reading = notes }
        mac.change { $0.isSecureInputOn = true }
        #expect(try await act(["kind": "type", "text": "guess"]) == .failed("the control changed"))
        mac.change { $0.isSecureInputOn = false }
        mac.change { $0.focus = nil }
        #expect(try await act(["kind": "type", "text": "hello"]) == .failed("the control changed"), "the field with the keyboard is not known")
        #expect(events.steps.isEmpty)
    }

    @Test func nothingHavingTheKeyboardIsKnownToo() throws {
        let mac = FakeMac()
        let held = Surroundings.focusCheck({ mac.now.focus }, isSame: ==)
        let check = try #require(held)
        #expect(check())
        mac.change { $0.focus = nil }
        #expect(!check(), "a field had it")
        let empty = Surroundings.focusCheck({ mac.now.focus }, isSame: ==)
        let none = try #require(empty)
        #expect(none())
        mac.change { $0.focus = 3 }
        #expect(!none(), "a field has it now")
    }

    @Test func thePointerIsNotPutBackAfterStop() async {
        let events = RecordedEvents()
        let runner = InputRunner(events: events)
        let mac = mac
        // Stops while the last wait runs, after every step was sent. Not from here: the step still holds the lock.
        events.onPost = { _ in DispatchQueue.global().async { runner.cut() } }
        let end = await withCheckedContinuation { finished in
            runner.run(
                [.move(CGPoint(x: 1, y: 1)), .wait(milliseconds: 1000)], if: { true },
                last: { mac.change { $0.putBack.append(.zero) } }, done: { finished.resume(returning: $0) })
        }
        #expect(end == .finished && mac.now.putBack.isEmpty)
    }

    @Test(arguments: ["focus", "unknown", "password"]) func typingEndsWhenTheFocusMovesOrAPasswordBegins(_ how: String) async throws {
        events.onPost = { [mac] count in
            guard count == 3 else { return }
            mac.change {
                switch how {
                case "focus": $0.focus = 2
                case "unknown": $0.focus = nil
                default: $0.isSecureInputOn = true
                }
            }
        }
        #expect(try await act(["kind": "type", "text": .string(String(repeating: "word ", count: 2000))]) == .cut(partial: true))
        #expect(events.steps.count == 3, "not one letter more")
    }

    @Test func onlyTheCheckedAppIsOpened() async throws {
        let open: [String: JSONValue] = ["kind": "open_app", "app": "notes", "bundle": "com.example.notes"]
        #expect(try await act(open) == .failed("not the app that was checked"))
        let url = URL(fileURLWithPath: "/Example/Notes.app")
        mac.change { $0.app = url }
        #expect(try await act(open) == .done)
        #expect(mac.now.opened == [url] && events.steps.isEmpty)
        mac.change { $0.openError = CocoaError(.fileNoSuchFile) }
        if case .failed = try await act(open) {} else { Issue.record("a failed start is not done") }
    }

    @Test func anAppThatOpensAfterStopIsNotDone() async throws {
        mac.change { $0.app = URL(fileURLWithPath: "/Example/Notes.app") }
        mac.change { $0.holdsOpening = true }
        async let end = act(["kind": "open_app", "app": "notes", "bundle": "com.example.notes"])
        for _ in 0..<1000 where mac.now.finishOpening == nil { try await Task.sleep(for: .milliseconds(2)) }
        input.releaseAll()
        mac.now.finishOpening?()
        #expect(try await end == .cut(partial: true))
    }

    /// The real watcher is never started. Made events are handed to it.
    @Test func thePersonsInputIsNoticedAndMaximussOwnIsNot() throws {
        var (notices, points): ([PersonWatcher.Notice], [CGPoint]) = ([], [])
        let watcher = PersonWatcher(onNotice: { notices.append($0) }, onPointer: { points.append($0) }, onPassword: { _ in })
        func move(_ x: Double) throws -> CGEvent {
            try #require(CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: x, y: 0), mouseButton: .left))
        }
        watcher.saw(try move(100))
        watcher.saw(try move(102))
        #expect(notices.isEmpty && points.count == 2, "a nudge is not a takeover")
        watcher.saw(try move(140))
        #expect(notices == [.used(.mouse)])
        watcher.saw(try #require(OwnEvents.make(.move(CGPoint(x: 500, y: 0)), source: nil).first))
        #expect(notices.count == 1 && points.count == 3)
        watcher.saw(try #require(CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: true)))
        #expect(notices.last == .escape && points.count == 3)
        watcher.stop()
    }

    @Test func theLiveModeNeedsThePersonsSetting() {
        #expect(throws: LiveError.notTurnedOn) { try Live(settings: AppSettings()) { [] } }
    }
}
