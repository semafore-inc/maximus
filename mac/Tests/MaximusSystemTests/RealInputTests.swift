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
    /// A made-up control number in a made-up app.
    static func field(_ number: Int, process: Int32 = 100) -> ControlIdentity { ControlIdentity(process: process, element: number) }
    struct State {
        var reading = ControlReading(at: Place(found: true, label: "Notes", role: "text area", secure: false, app: "Notes", bundle: "com.example.notes"), identity: FakeMac.field(1))
        var isSecureInputOn = false
        /// Nothing when the app does not say.
        var focus: Int? = 1
        var isCovered = false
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

    let keyboard = OwnKeyboard()

    var surroundings: Surroundings {
        Surroundings(
            isSecureInputOn: { self.now.isSecureInputOn }, read: { _, _ in self.now.reading },
            focus: { if let focus = self.now.focus { FakeMac.field(focus) } else { throw NoAnswer() } },
            isCovered: { _, _ in self.now.isCovered }, keyboard: keyboard,
            pointer: { CGPoint(x: 7, y: 9) }, putPointerBack: { point in self.change { $0.putBack.append(point) } },
            findApp: { _, _ in self.now.app },
            openApp: { url, done in
                self.change { $0.opened.append(url) }
                let error = self.now.openError
                if self.now.holdsOpening { self.change { $0.finishOpening = { done(error) } } } else { done(error) }
            })
    }
}

extension InputStep {
    /// The letters of this step.
    var typed: String {
        switch self {
        case .stroke(let stroke): stroke.text
        case .text(let text): text
        default: ""
        }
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
        return await withCheckedContinuation { done in input.perform(action, expecting: expected, reply: StepReply { result, _ in done.resume(returning: result) }) }
    }
    @Test func completedTypingReportsCountsThroughTheInputCallback() async throws {
        mac.change { $0.reading.value = "private" }
        let mac = mac
        events.onPost = { _ in mac.change { $0.reading.value = "private Agenda" } }
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1,
            "kind": "type", "text": "Agenda"]))
        let (outcome, facts) = await withCheckedContinuation { done in
            input.perform(action, expecting: mac.now.reading, reply: StepReply(observing: { outcome, _, facts in
                done.resume(returning: (outcome, facts))
            }))
        }
        #expect(outcome == .done)
        #expect(facts == .object(["text": .array([0, 1]), "changed": true]))
        let event = CoreEvent.performed(id: "a", outcome, facts: facts)
        #expect(event.json["now"] == facts)
    }

    private func factsOfTyping(_ text: String) async throws -> (Outcome, JSONValue?) {
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1, "kind": "type", "text": .string(text)]))
        return await withCheckedContinuation { done in
            input.perform(action, expecting: mac.now.reading, reply: StepReply(observing: { outcome, _, facts in done.resume(returning: (outcome, facts)) }))
        }
    }

    /// The page draws the letters some time after the last key.
    @Test func aTextThatShowsLateIsStillFound() async throws {
        mac.change { $0.reading.isEmptyField = true }
        let mac = mac
        events.onPost = { count in
            guard count == 2 else { return }
            DispatchQueue.global().asyncAfter(deadline: .now() + 0.12) { mac.change { ($0.reading.value, $0.reading.isEmptyField) = ("Hi", false) } }
        }
        let (outcome, facts) = try await factsOfTyping("Hi")
        #expect(outcome == .done && facts == .object(["text": .array([0, 1]), "changed": true]))
    }

    @Test func aTextThatNeverShowsIsSaidToBeMissing() async throws {
        mac.change { $0.reading.isEmptyField = true }
        let (outcome, facts) = try await factsOfTyping("Hi")
        #expect(outcome == .done && facts == .object(["text": .array([0, 0]), "changed": false]))
    }

    /// A page can have a shortcut on every letter. Where nothing takes text, letters must not press them.
    @Test func onlyAFieldGetsSingleKeys() async throws {
        #expect(try await act(["kind": "type", "text": "Hello"]) == .done)
        #expect(events.steps.map(\.typed).joined() == "Hello" && events.steps.count == 5)
        let before = events.steps.count
        mac.change { $0.reading.at.role = "group" }
        #expect(try await act(["kind": "type", "text": "Hello"]) == .done)
        #expect(Array(events.steps.dropFirst(before)) == [.text("Hello")])
        // The first letter would open the editor of the cell, another control, and the rest would be held back.
        mac.change { $0.reading.at.role = "cell" }
        #expect(try await act(["kind": "type", "text": "Hello"]) == .done)
        #expect(events.steps.last == .text("Hello"))
    }

    private let click: [String: JSONValue] = ["kind": "click", "x": 500, "y": 500]

    /// The main thread is busy when the step ends. A picture taken meanwhile shows what the step did.
    @Test func theEndIsWhenTheInputWasSentAndNotWhenTheAppHearsOfIt() async throws {
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1].merging(click) { $1 }))
        let (outcome, at, heard) = await withCheckedContinuation { done in
            input.perform(action, expecting: mac.now.reading, reply: StepReply { done.resume(returning: ($0, $1, SystemClock.now)) })
            let end = SystemClock.now + 2000
            while mac.now.putBack.isEmpty, SystemClock.now < end { usleep(1000) }
            usleep(300_000)
        }
        #expect(outcome == .done)
        #expect(try #require(at) + 200 <= heard)
    }

    private final class TimedPosts: EventPosting, @unchecked Sendable {
        private let lock = NSLock()
        private var list: [(step: InputStep, at: UInt64)] = []
        var posts: [(step: InputStep, at: UInt64)] { lock.withLock { list } }
        func post(_ step: InputStep) {
            lock.withLock { list.append((step, SystemClock.now)) }
            // As if macOS took a moment. An app can react to the key in this time.
            usleep(5000)
        }
    }

    /// An app reacts when a key goes down, and may be done before it comes up. The picture of that must count as a later one,
    /// or on a still screen no other one shows what the step did, and it is taken for failed.
    @Test func aKeyCountsFromWhenItGoesDownAndTextFromItsLastPiece() async throws {
        for (fields, isLast) in [
            (["kind": "key", "keys": ["cmd", "left"]], { if case .keyDown = $0 { true } else { false } }),
            (["kind": "type", "text": "Hello, this is longer than one piece of text"], { if case .stroke = $0 { true } else { false } }),
        ] as [([String: JSONValue], (InputStep) -> Bool)] {
            let posts = TimedPosts()
            let input = RealInput(events: posts, around: mac.surroundings) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
            let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1].merging(fields) { $1 }))
            let at = await withCheckedContinuation { done in
                input.perform(action, expecting: mac.now.reading, reply: StepReply { done.resume(returning: $1) })
            }
            let counts = posts.posts.filter { isLast($0.step) }
            let last = try #require(counts.last)
            #expect(try #require(at) <= last.at)
            if counts.count > 1 { #expect(try #require(at) > counts[counts.count - 2].at, "the pieces before it are no reason") }
        }
    }

    @Test func aClickCountsFromItsEnd() async throws {
        let posts = TimedPosts()
        let input = RealInput(events: posts, around: mac.surroundings) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1].merging(click) { $1 }))
        let at = await withCheckedContinuation { done in
            input.perform(action, expecting: mac.now.reading, reply: StepReply { done.resume(returning: $1) })
        }
        #expect(try #require(at) >= #require(posts.posts.last?.at))
    }

    private static let long: [String: JSONValue] = ["kind": "type", "text": "Hello, this is longer than one piece of text"]

    /// Types a long text while `change` happens to the focused control after the first piece.
    private func typeWhile(_ change: @escaping @Sendable (inout FakeMac.State) -> Void) async throws -> Outcome {
        let expected = mac.now.reading, mac = mac
        let posts = Interrupted { mac.change(change) }
        let input = RealInput(events: posts, around: mac.surroundings) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
        let action = try Action(.object(["epoch": 1, "task": "t", "rev": 1, "id": "a", "frame": 1, "display": 1].merging(Self.long) { $1 }))
        return await withCheckedContinuation { done in
            input.perform(action, expecting: expected, reply: StepReply { result, _ in done.resume(returning: result) })
        }
    }

    private final class Interrupted: EventPosting, @unchecked Sendable {
        private let lock = NSLock(), then: @Sendable () -> Void
        private var count = 0
        init(then: @escaping @Sendable () -> Void) { self.then = then }
        func post(_ step: InputStep) { if lock.withLock({ count += 1; return count == 1 }) { then() } }
    }

    /// The message field of many web pages is a new control after every letter.
    @Test func aFieldThatThePageBuildsAnewGetsTheWholeText() async throws {
        #expect(try await typeWhile { ($0.focus, $0.reading.identity) = (2, FakeMac.field(2)) } == .done)
        #expect(try await typeWhile { ($0.focus, $0.reading.identity, $0.reading.at.label) = (3, FakeMac.field(3), "") } == .done, "its name was a placeholder")
    }

    @Test func theRestOfATextGoesNowhereElse() async throws {
        let others: [@Sendable (inout FakeMac.State) -> Void] = [
            { ($0.focus, $0.reading.identity, $0.reading.at.label) = (2, FakeMac.field(2), "Search") },
            { ($0.focus, $0.reading.identity, $0.reading.at.role) = (2, FakeMac.field(2), "button") },
            { ($0.focus, $0.reading.identity, $0.reading.at.secure) = (2, FakeMac.field(2), true) },
            { ($0.focus, $0.reading.identity, $0.reading.at.secure) = (2, FakeMac.field(2), nil) },
            { ($0.focus, $0.reading.identity) = (2, FakeMac.field(2, process: 7)) },
            { ($0.focus, $0.reading.identity, $0.reading.at.bundle) = (2, FakeMac.field(2), "com.example.chat") },
            { ($0.focus, $0.reading) = (nil, .nothing) },
            { ($0.focus, $0.isSecureInputOn) = (2, true) },
        ]
        let before = mac.now
        for other in others {
            mac.change { $0 = before }
            #expect(try await typeWhile(other) == .cut(partial: true))
        }
    }

    /// Someone who reads the log has to find out whether the person, the app or Maximus was the reason.
    @Test func theLogSaysWhyKeysStop() {
        let around = mac.surroundings
        #expect(around.whyKeysStop(FakeMac.field(1)) == nil)
        #expect(around.whyKeysStop(FakeMac.field(2)) == "another control of the same app has the keyboard")
        #expect(around.whyKeysStop(FakeMac.field(1, process: 7)) == "another app has the keyboard")
        #expect(around.whyKeysStop(nil) == "no control was checked")
        mac.change { $0.focus = nil }
        #expect(around.whyKeysStop(FakeMac.field(1)) == "the app did not say what has the keyboard")
    }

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
        #expect(events.steps.suffix(5).map(\.typed).joined() == "Hello")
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

    @Test func aHiddenAppGetsNothing() async throws {
        let notes = mac.now.reading
        mac.change { $0.reading = .hidden }
        #expect(try await act(click, expecting: notes) == .failed("the control changed"), "hidden since the check")
        let key: [String: JSONValue] = ["kind": "key", "keys": ["left"]]
        #expect(try await act(key, expecting: .hidden) == .failed("the control changed"), "even if the core had agreed")
        mac.change { $0.reading = ControlReading(at: notes.at, to: .hidden, identity: notes.identity) }
        #expect(try await act(["kind": "drag", "x": 0, "y": 0, "x2": 100, "y2": 100]) == .failed("the control changed"))
        #expect(events.steps.isEmpty)
    }

    @Test func aDragIsCalledOffIfAHiddenAppOpensWhereItWouldEnd() async throws {
        events.onPost = { [mac] count in if count == 5 { mac.change { $0.isCovered = true } } }
        #expect(try await act(["kind": "drag", "x": 0, "y": 0, "x2": 100, "y2": 100]) == .cut(partial: true))
        #expect(events.steps.suffix(4) == [.keyDown(53, []), .keyUp(53, []), .drag(.zero), .release(.left, .zero, clicks: 1)])
    }

    @Test func aScrollIsCheckedOnceMoreToo() async throws {
        events.onPost = { [mac] _ in mac.change { $0.isCovered = true } }
        #expect(try await act(["kind": "scroll", "x": 5, "y": 5, "dx": 0, "dy": 100]) == .cut(partial: true))
        #expect(events.steps == [.move(CGPoint(x: 5, y: 5))])
    }

    @Test func aCutDragFromAButtonNeverComesBackToIt() async throws {
        mac.change { $0.reading.at.role = "button" }
        events.onPost = { [mac] count in if count == 5 { mac.change { $0.isCovered = true } } }
        #expect(try await act(["kind": "drag", "x": 500, "y": 500, "x2": 900, "y2": 900]) == .cut(partial: true))
        #expect(!events.steps.contains(.release(.left, CGPoint(x: 500, y: 500), clicks: 1)))
    }

    @Test func aControlThatOnlyLooksTheSameIsAnotherOne() async throws {
        let first = mac.now.reading
        mac.change { $0.reading.identity = FakeMac.field(2) }
        #expect(try await act(click, expecting: first) == .failed("the control changed"))
        mac.change { $0.reading.identity = nil }
        #expect(try await act(click) == .failed("the control changed"), "which one it is was never known")
        #expect(events.steps.isEmpty)
    }

    /// Return or Command and S with nothing focused still go to one app, and it has to be the same one.
    @Test func keysGoOnlyToTheAppThatWasInFront() async throws {
        let key: [String: JSONValue] = ["kind": "key", "keys": ["left"]]
        let front = ControlReading(at: Place(found: false, app: "Notes", bundle: "com.example.notes"), identity: FakeMac.field(1))
        mac.change { $0.reading = front }
        #expect(try await act(key) == .done)
        let sent = events.steps.count
        mac.change { $0.reading.identity = FakeMac.field(1, process: 200) }
        #expect(try await act(key, expecting: front) == .failed("the control changed"))
        mac.change { $0.reading = front }
        mac.change { $0.focus = 9 }
        #expect(try await act(key, expecting: front) == .failed("the control changed"), "it changed while it was read")
        #expect(try await act(key, expecting: .nothing) == .failed("the control changed"), "nobody knew where they would go")
        #expect(events.steps.count == sent)
    }

    @Test func maximusNeverTypesIntoItself() async throws {
        let type: [String: JSONValue] = ["kind": "type", "text": .string(String(repeating: "word ", count: 200))]
        mac.keyboard.isHeld = true
        #expect(try await act(type) == .failed("Maximus itself has the keyboard"))
        #expect(events.steps.isEmpty)
        #expect(try await act(click) == .done, "a click does not go to the keyboard's window")
        var asked = 0
        mac.keyboard.onGiveUp = { [mac] in
            asked += 1
            mac.keyboard.isHeld = false
        }
        #expect(try await act(["kind": "type", "text": "Hi"]) == .done)
        #expect(asked == 1 && events.steps.map(\.typed).joined() == "Hi")

        let before = events.steps.count
        events.onPost = { [mac] in if $0 == before + 3 { mac.keyboard.isHeld = true } }
        #expect(try await act(type) == .cut(partial: true), "the bar took it half way")
        #expect(events.steps.count == before + 3)
        mac.keyboard.isHeld = false
        let last = events.steps.count
        events.onPost = { [mac] in if $0 == last + 1 { mac.keyboard.isHeld = true } }
        #expect(try await act(["kind": "type", "text": "Hi"]) == .cut(partial: true), "never called done")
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
                last: { mac.change { $0.putBack.append(.zero) } }, done: { end, _ in finished.resume(returning: end) })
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
        let watcher = PersonWatcher(
            password: PasswordWatch(isSecureInputOn: { false }, isPasswordFocused: { $0(false) }, onPassword: { _ in }),
            onNotice: { notices.append($0) }, onPointer: { points.append($0) })
        func move(_ x: Double) throws -> CGEvent {
            try #require(CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: x, y: 0), mouseButton: .left))
        }
        watcher.saw(try move(100))
        watcher.saw(try move(102))
        #expect(notices.isEmpty && points.count == 2, "a nudge is not a takeover")
        watcher.saw(try move(140))
        #expect(notices == [.used(.pointer)])
        watcher.saw(try #require(OwnEvents.make(.move(CGPoint(x: 500, y: 0)), source: nil).first))
        #expect(notices.count == 1 && points.count == 3)
        watcher.saw(try #require(CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: true)))
        #expect(notices.last == .escape && points.count == 3)
        watcher.stop()
    }

    /// The real screen, microphone and input stop at once if a test makes them by mistake.
    @Test func aTestIsRecognised() { #expect(Live.isTest) }
}
