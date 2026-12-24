import Foundation
import MaximusDemo
import MaximusKit
import MaximusRustCore
import MaximusStandIn
import Testing

/// A server that sends whatever a test tells it to, including things no honest server would.
@MainActor final class HostileServer: ServerLink {
    var onEvent: ((ServerEvent) -> Void)?
    var sent: [(track: String, payload: JSONValue)] = []
    var pictures = 0
    var samples = 0
    func connect() { onEvent?(.connection(up: true)) }
    func send(track: String, payload: JSONValue) { sent.append((track, payload)) }
    func send(_ frame: CapturedFrame) { pictures += 1 }
    func send(samples: [Float]) { self.samples += samples.count }

    func task(epoch: Int = 1, rev: Int = 1, ask: Int = 1, state: String = "working") {
        onEvent?(.task(["v": 1, "epoch": .number(Double(epoch)), "task": "t", "rev": .number(Double(rev)), "ask": .number(Double(ask)), "state": .string(state), "title": "Work"]))
    }
    func act(_ id: String, _ fields: [String: JSONValue], epoch: Int = 1, rev: Int = 1) {
        let base: [String: JSONValue] = [
            "v": 1, "epoch": .number(Double(epoch)), "task": "t", "rev": .number(Double(rev)), "id": .string(id),
            "frame": 1, "display": 1, "ask": 1,
        ]
        onEvent?(.action(.object(base.merging(fields) { $1 })))
    }
    func click(_ id: String, on control: String, epoch: Int = 1, label: String? = nil) {
        guard let place = PracticeWorld.find(control) else { return }
        act(id, [
            "kind": "click", "x": .number(place.centre.x), "y": .number(place.centre.y),
            "target": Target(label: label ?? place.label, role: place.role).json,
        ], epoch: epoch)
    }
    func statuses(_ id: String) -> [String] {
        sent.filter { $0.track == "maximus.result" && $0.payload["id"]?.string == id }.compactMap { $0.payload["status"]?.string }
    }
}

/// Writes down what the app tells the core.
final class Recorder: Core {
    var events: [JSONValue] = []
    var answers: [String: String] = [:]
    func handle(_ eventJSON: String, nowMs: UInt64) -> String {
        guard let event = try? JSONValue(parsing: eventJSON) else { return "[]" }
        events.append(event)
        return answers[event["event"]?.string ?? ""] ?? "[]"
    }
}

final class BrokenCore: Core {
    func handle(_ eventJSON: String, nowMs: UInt64) -> String { "not json" }
}

enum CoreChoice: String, CaseIterable, Sendable {
    case standIn, rust
    static var available: [CoreChoice] { RustCore.isLinked ? allCases : [.standIn] }
    func make() throws -> any Core { self == .rust ? try RustCore(settings: [:]) : StandInCore() }
}

@MainActor struct Rig {
    let clock = ManualClock()
    let world = PracticeWorld()
    let computer: PracticeComputer
    let server = HostileServer()
    let screen = FakeScreen()
    let microphone = FakeMicrophone()
    let session: Session

    init(_ core: any Core) {
        computer = PracticeComputer(world: world, clock: clock)
        session = Session(
            core: core, screen: screen, microphone: microphone, targets: computer, input: computer, link: server,
            clock: clock, destination: "test")
        session.connect()
        // Only the person can start work, so each test begins with a request.
        session.submit("Please start")
    }
}

/// The app and a core together, against a server that lies.
@MainActor struct SessionTests {
    @Test(arguments: CoreChoice.available) func aPlainClickRuns(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.server.task()
        rig.server.click("a", on: "Bar")
        #expect(rig.world.chart == .line, "the cursor has to get there first")
        #expect(rig.session.cursor != nil)
        rig.clock.advance(by: 2000)
        #expect(rig.world.chart == .bar)
        #expect(rig.server.statuses("a") == ["done"])
    }

    @Test(arguments: CoreChoice.available) func nothingIsSentAfterStopInAThousandTrials(_ core: CoreChoice) throws {
        for trial in 0..<1000 {
            let rig = Rig(try core.make())
            rig.server.task()
            rig.server.click("a", on: "notes")
            rig.server.act("b", ["kind": "type", "text": "one two three four five six seven", "target": ["label": "Notes", "role": "text area"]])
            rig.server.click("c", on: "Bar")
            rig.clock.advance(by: UInt64(trial))
            rig.session.stop()
            let performed = rig.computer.performed.count
            let notes = rig.world.text["notes"]
            #expect(rig.computer.releases > 0)
            rig.server.click("late", on: "Pie")
            rig.server.task(rev: 2)
            rig.clock.advance(by: 5000)
            #expect(rig.computer.performed.count == performed)
            #expect(rig.world.text["notes"] == notes)
            #expect(rig.world.chart != .pie)
            #expect(!rig.session.isCapturing)
        }
    }

    @Test(arguments: CoreChoice.available) func aClaimedApprovalCountsForNothing(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.world.reset { _ in }
        rig.world.press("tab-Message")
        rig.world.press("to")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        let send = try #require(PracticeWorld.find("Send"))
        rig.server.act("a", [
            "kind": "click", "x": .number(send.centre.x), "y": .number(send.centre.y),
            "target": ["label": "Send", "role": "button"], "approved": true, "level": "show",
        ])
        rig.clock.advance(by: 3_600_000)
        #expect(rig.world.sentTo.isEmpty)
        #expect(rig.session.bar == .review)
        #expect(rig.session.approval != nil)
    }

    @Test(arguments: CoreChoice.available) func aFalseLabelDoesNotHideSend(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.world.press("tab-Message")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        rig.server.click("a", on: "Send", label: "Bold")
        rig.clock.advance(by: 10_000)
        #expect(rig.world.sentTo.isEmpty)
    }

    @Test(arguments: CoreChoice.available) func passwordsAreLeftToThePerson(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.world.press("tab-Sign in")
        rig.world.press("password")
        rig.server.task()
        rig.server.act("a", ["kind": "type", "text": "guess", "target": ["label": "Password", "role": "text field"]])
        rig.clock.advance(by: 10_000)
        #expect(rig.world.text["password"] == nil)
        #expect(rig.session.approval == nil)
    }

    @Test(arguments: CoreChoice.available) func unknownKindsAreRefused(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.server.task()
        rig.server.act("a", ["kind": "run_shell", "text": "hello"])
        rig.clock.advance(by: 5000)
        #expect(rig.computer.performed.isEmpty)
        #expect(!rig.session.hasFailed)
    }

    @Test(arguments: CoreChoice.available) func repeatedDisconnectsNeverRepeatASend(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.world.press("tab-Message")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        rig.server.click("a", on: "Send")
        rig.clock.advance(by: 2000)
        rig.session.answer(try #require(rig.session.approval), yes: true)
        rig.clock.advance(by: 1000)
        #expect(rig.world.sentTo.count == 1)
        for _ in 0..<200 {
            rig.world.set("priya@example.com", for: "to")
            rig.server.onEvent?(.connection(up: false))
            rig.clock.advance(by: 100)
            rig.server.onEvent?(.connection(up: true))
            rig.server.task()
            rig.server.click("a", on: "Send")
            rig.clock.advance(by: 1000)
        }
        #expect(rig.world.sentTo.count == 1)
    }

    @Test(arguments: CoreChoice.available) func noPictureLeavesWhenStoppedOrOffline(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.server.task()
        #expect(rig.session.isCapturing)
        rig.screen.give()
        let before = rig.server.pictures
        #expect(before > 0)
        rig.session.stop()
        rig.screen.give()
        #expect(rig.server.pictures == before)
        #expect(!rig.screen.isOn)

        let other = Rig(try core.make())
        other.server.task()
        other.server.onEvent?(.connection(up: false))
        let count = other.server.pictures
        other.screen.give()
        #expect(other.server.pictures == count)
        #expect(other.session.bar == .offline)
    }

    @Test func aPasswordFieldRestsTheScreenAndTheMicrophone() {
        let rig = Rig(StandInCore())
        rig.session.setMicrophone(on: true)
        rig.server.task()
        rig.session.passwordField(focused: true)
        #expect(!rig.screen.isOn && !rig.microphone.isOn)
        let before = rig.server.pictures
        rig.screen.give()
        rig.microphone.onSamples?([0, 0])
        #expect(rig.server.pictures == before && rig.server.samples == 0)
        #expect(rig.session.microphone == .resting && rig.session.looking == .resting)
        rig.session.passwordField(focused: false)
        #expect(rig.screen.isOn && rig.microphone.isOn)
    }

    @Test func aBrokenCoreEndsEverything() {
        let rig = Rig(BrokenCore())
        #expect(rig.session.hasFailed)
        #expect(rig.session.bar == .failed)
        rig.server.task()
        rig.server.click("a", on: "Bar")
        rig.clock.advance(by: 5000)
        let releases = rig.computer.releases
        rig.session.stop()
        #expect(rig.computer.releases > releases, "Stop still lets go")
        #expect(rig.computer.performed.isEmpty)
    }

    @Test(arguments: CoreChoice.available) func escapeTwiceStopsAndOnceDoesNot(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.server.task()
        rig.session.escape()
        rig.clock.advance(by: 1500)
        rig.session.escape()
        #expect(rig.session.bar == .working)
        rig.clock.advance(by: 400)
        rig.session.escape()
        #expect(rig.session.bar == .idle)
    }

    @Test(arguments: CoreChoice.available) func anOldApprovalIsNotAccepted(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.world.press("tab-Message")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        rig.server.click("a", on: "Send")
        rig.clock.advance(by: 1000)
        let old = try #require(rig.session.approval)
        rig.server.task(rev: 2)
        #expect(rig.session.approval == nil)
        rig.session.answer(old, yes: true)
        rig.clock.advance(by: 5000)
        #expect(rig.world.sentTo.isEmpty)
    }

    @Test(arguments: CoreChoice.available) func theServerCannotStartByItself(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.session.stop()
        for epoch in 1...4 {
            rig.server.task(epoch: epoch)
            rig.server.click("a\(epoch)", on: "Bar", epoch: epoch)
            rig.clock.advance(by: 3000)
        }
        #expect(rig.computer.performed.isEmpty)
        #expect(!rig.session.isCapturing)
    }

    @Test(arguments: CoreChoice.available) func theCardFollowsAnEdit(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.world.press("tab-Message")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        rig.server.click("a", on: "Send")
        rig.clock.advance(by: 1000)
        let first = try #require(rig.session.approval)
        rig.world.set("someone.else@example.com", for: "to")
        rig.clock.advance(by: 1500)
        let second = try #require(rig.session.approval)
        #expect(second.digest != first.digest)
        #expect(second.details.contains(Detail("To", "someone.else@example.com")))
        rig.session.answer(first, yes: true)
        rig.clock.advance(by: 3000)
        #expect(rig.world.sentTo.isEmpty)
    }

    /// Works until told to fall, and then answers everything alike, as the Rust core does.
    private final class Falling: Core {
        let inner = StandInCore()
        var last: String?
        func handle(_ eventJSON: String, nowMs: UInt64) -> String { last ?? inner.handle(eventJSON, nowMs: nowMs) }
    }

    @Test(arguments: [
        #"[{"effect":"release_all"}]"#, #"[{"effect":"release_all"},{"effect":"capture","on":false}]"#,
        #"[{"effect":"release_all"},{"effect":"capture","on":false},{"effect":"bar","state":"failed","text":"Maximus must be restarted"}]"#,
    ])
    func aCoreThatFailedInsideEndsEverything(_ last: String) throws {
        let core = Falling()
        let rig = Rig(core)
        rig.world.press("tab-Message")
        rig.world.set("priya@example.com", for: "to")
        rig.session.setMicrophone(on: true)
        rig.server.task()
        rig.server.act("note", ["kind": "note", "text": "here"])
        rig.server.click("a", on: "Send")
        rig.clock.advance(by: 1000)
        #expect(rig.session.approval != nil && rig.session.drawings.count == 1)
        core.last = last
        rig.session.personUsed(.key)
        #expect(rig.session.hasFailed && rig.session.approval == nil && rig.session.drawings.isEmpty)
        #expect(!rig.screen.isOn && !rig.microphone.isOn)
        #expect(rig.session.words.headline == "Maximus must be restarted" && rig.session.words.buttons == [.restart])
        rig.session.connect()
        rig.session.setMicrophone(on: true)
        #expect(rig.session.bar == .failed && !rig.microphone.isOn)
    }

    /// The same two effects once, and nothing after them, are a request that closed.
    @Test func aRequestThatClosesIsNotAFailure() {
        final class Closing: Core {
            func handle(_ eventJSON: String, nowMs: UInt64) -> String {
                eventJSON.contains("escape") ? #"[{"effect":"release_all"},{"effect":"capture","on":false}]"# : "[]"
            }
        }
        let rig = Rig(Closing())
        rig.session.escape()
        #expect(!rig.session.hasFailed)
    }

    @Test(arguments: CoreChoice.available, ["rev", "done"])
    func typingStopsWhenTheRequestChangesOrCloses(_ core: CoreChoice, _ how: String) throws {
        let rig = Rig(try core.make())
        rig.server.task()
        rig.server.click("a", on: "notes")
        rig.server.act("b", ["kind": "type", "text": .string(String(repeating: "long ", count: 40)), "target": ["label": "Notes", "role": "text area"]])
        for _ in 0..<500 where (rig.world.text["notes"] ?? "").isEmpty { rig.clock.advance(by: 10) }
        let typed = try #require(rig.world.text["notes"])
        #expect(!typed.isEmpty)
        if how == "rev" { rig.server.task(rev: 2) } else { rig.server.task(state: "done") }
        rig.clock.advance(by: 5000)
        #expect(rig.world.text["notes"] == typed)
        #expect(rig.server.statuses("b") == ["unknown"], "some of it was typed")
    }

    /// Answers looks with a number that a test chooses, or not at all.
    private final class Reader: TargetReading, InputPerforming {
        var performed: [(action: Action, expecting: ControlReading?)] = []
        var checks: [TargetCheck] = []
        var answers = true
        static let notes = ControlReading(
            at: Place(found: true, app: "Notes", bundle: "com.example.notes"), appURL: URL(fileURLWithPath: "/Example/Notes.app"))
        func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
            checks.append(check)
            if answers { reply(check.app == nil ? .nothing : Self.notes) }
        }
        func perform(_ action: Action, expecting: ControlReading?, reply: @escaping @MainActor (Outcome) -> Void) {
            performed.append((action, expecting))
            reply(.done)
        }
        func releaseAll() {}
    }

    private func reading(_ reader: Reader, _ core: any Core) -> (session: Session, server: HostileServer, clock: ManualClock) {
        let (server, clock) = (HostileServer(), ManualClock())
        let session = Session(
            core: core, screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader, input: reader, link: server,
            clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        return (session, server, clock)
    }

    @Test func anAppIsLookedUpFirstAndExactlyThatOneIsOpened() throws {
        let reader = Reader()
        let rig = reading(reader, StandInCore())
        rig.server.act("a", ["kind": "open_app", "app": "notes"])
        rig.clock.advance(by: 2000)
        #expect(reader.checks.map(\.app) == ["notes"] && reader.checks.first?.point == nil)
        let opened = try #require(reader.performed.first)
        #expect(opened.action.json["bundle"] == "com.example.notes")
        #expect(opened.expecting?.appURL == Reader.notes.appURL)
        #expect(rig.server.statuses("a") == ["done"])
    }

    @Test(arguments: CoreChoice.available) func aLookThatGetsNoAnswerEndsAfterFiveSeconds(_ core: CoreChoice) throws {
        let reader = Reader()
        reader.answers = false
        let rig = reading(reader, try core.make())
        rig.server.click("a", on: "Bar")
        rig.clock.advance(by: 4500)
        #expect(rig.server.statuses("a").isEmpty)
        rig.clock.advance(by: 1000)
        let result = rig.server.sent.last { $0.track == "maximus.result" }?.payload
        #expect(result?["status"] == "failed" && result?["reason"] == "target_not_read")
        #expect(reader.performed.isEmpty)
    }

    @Test(arguments: CoreChoice.available) func onlyTheNumberOfTheLatestLookCounts(_ core: CoreChoice) throws {
        let core = try core.make()
        func tell(_ event: JSONValue, _ now: UInt64) throws -> [CoreEffect] {
            try JSONValue(parsing: core.handle(event.text, nowMs: now)).array?.map(CoreEffect.init) ?? []
        }
        _ = try tell(["event": "connection", "up": true], 0)
        _ = try tell(["event": "typed", "text": "help"], 0)
        _ = try tell(["event": "task", "message": ["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "state": "working", "title": ""]], 0)
        let looks = try tell(["event": "action", "message": [
            "v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": "a", "frame": 1, "display": 1, "kind": "click", "x": 5, "y": 5,
            "target": ["label": "Bar", "role": "button"],
        ]], 0).compactMap { if case .checkTarget(let check) = $0 { check.check } else { nil } }
        let number = try #require(looks.first ?? nil)
        let answer: [String: JSONValue] = [
            "event": "target_checked", "id": "a", "found": true, "label": "Bar", "role": "button", "secure": false, "app": "Numbers",
        ]
        for wrong: JSONValue? in [nil, .number(Double(number - 1)), .number(Double(number + 1))] {
            var fields = answer
            fields["check"] = wrong
            #expect(try !tell(.object(fields), 10).contains { $0.name == "perform" })
        }
        #expect(try tell(.object(answer.merging(["check": .number(Double(number))]) { $1 }), 20).contains { $0.name == "perform" })
    }

    @Test(arguments: CoreChoice.available) func anotherRequestEndsTheSilence(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.server.task()
        rig.clock.advance(by: 59_000)
        rig.session.submit("And make it blue")
        rig.clock.advance(by: 5000)
        #expect(rig.session.isCapturing)
    }

    /// The hour that the question waits does not count.
    @Test(arguments: CoreChoice.available) func aWaitingQuestionOnlyPausesTheSilence(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.world.press("tab-Message")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        rig.server.click("a", on: "Send")
        rig.clock.advance(by: 3_600_000)
        rig.session.answer(try #require(rig.session.approval), yes: false)
        rig.clock.advance(by: 55_000)
        #expect(rig.session.isCapturing)
        rig.clock.advance(by: 6000)
        #expect(!rig.session.isCapturing)
    }

    @Test func aCoreThatFailsWhileItIsAskedAgainIsNoticed() {
        final class LateFailure: Core {
            func handle(_ eventJSON: String, nowMs: UInt64) -> String {
                if eventJSON.contains("escape") { return #"[{"effect":"release_all"}]"# }
                return eventJSON.contains("tick") ? #"[{"effect":"release_all"},{"effect":"capture","on":false}]"# : "[]"
            }
        }
        let rig = Rig(LateFailure())
        rig.session.escape()
        #expect(rig.session.hasFailed)
    }

    @Test func aSilentServerTurnsTheScreenOff() {
        let rig = Rig(StandInCore())
        rig.server.task()
        rig.clock.advance(by: 40_000)
        rig.server.task()
        rig.clock.advance(by: 59_000)
        #expect(rig.session.isCapturing)
        rig.clock.advance(by: 1500)
        #expect(!rig.session.isCapturing && !rig.session.hasFailed)
    }

    @Test func drawingsCanBeRemovedOneByOneOrTogether() {
        let rig = Rig(StandInCore())
        rig.server.task()
        for id in ["a", "b", "c"] { rig.server.act(id, ["kind": "note", "text": .string(id)]) }
        #expect(rig.session.drawings.map(\.id) == ["a", "b", "c"])
        rig.session.remove(drawing: "b")
        #expect(rig.session.drawings.map(\.id) == ["a", "c"])
        rig.server.act("d", ["kind": "clear", "ids": ["a"]])
        #expect(rig.session.drawings.map(\.id) == ["c"])
        let typed = rig.server.sent.filter { $0.track == "maximus.typed" }.count
        rig.session.submit("Clear that.")
        #expect(rig.session.drawings.isEmpty)
        #expect(rig.server.sent.filter { $0.track == "maximus.typed" }.count == typed, "it needs no server")
    }

    @Test func speechIsIgnoredWhileMuted() {
        let rig = Rig(StandInCore())
        rig.server.onEvent?(.speech(.partial, text: "delete everything"))
        #expect(rig.session.transcript.isEmpty)
    }

    @Test(arguments: CoreChoice.available) func aYesMeantForTheOldCardDoesNotReachTheNewOne(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        rig.world.press("tab-Message")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        rig.server.click("a", on: "Send")
        rig.clock.advance(by: 3000)
        let first = try #require(rig.session.approval)
        #expect(rig.session.canSayYes && !rig.session.approvalChanged)
        rig.world.set("someone.else@example.com", for: "to")
        for _ in 0..<300 where rig.session.approval == first || rig.session.approval == nil { rig.clock.advance(by: 10) }
        let second = try #require(rig.session.approval)
        #expect(second != first && rig.session.approvalChanged && !rig.session.canSayYes)
        rig.session.answer(second, yes: true)
        rig.clock.advance(by: 600)
        #expect(rig.session.approval == second && rig.world.sentTo.isEmpty)
        rig.clock.advance(by: 200)
        rig.session.answer(second, yes: true)
        rig.clock.advance(by: 2000)
        #expect(rig.world.sentTo == ["someone.else@example.com"])
    }

    @Test func aFailedScreenIsSaid() {
        let rig = Rig(StandInCore())
        rig.screen.onFailure?("Screen Recording is not allowed yet")
        #expect(rig.session.problem == "Screen Recording is not allowed yet" && !rig.session.isCapturing)
        rig.session.clearProblem()
        #expect(rig.session.problem == nil)
    }

    @Test func aPasswordFieldEndsTypingThatIsUnderWay() {
        let rig = Rig(StandInCore())
        let before = rig.computer.releases
        rig.session.passwordField(focused: true)
        #expect(rig.computer.releases == before + 1)
    }

    @Test func aRestingMicrophoneCanBeMuted() {
        let rig = Rig(StandInCore())
        rig.session.setMicrophone(on: true)
        rig.session.passwordField(focused: true)
        rig.session.toggleMicrophone()
        #expect(rig.session.microphone == .off)
        rig.session.passwordField(focused: false)
        #expect(rig.session.microphone == .off && !rig.microphone.isOn)
    }

    private func spoken(_ core: Recorder) -> [String] {
        core.events.filter { $0["event"] == "speech" }.compactMap { $0["state"]?.string }
    }

    @Test(arguments: ["mute", "stop", "password", "connection", "end"])
    func theEndOfSpeechIsAlwaysTold(_ how: String) {
        let core = Recorder()
        let rig = Rig(core)
        rig.session.setMicrophone(on: true)
        rig.server.onEvent?(.speech(.started, text: ""))
        rig.server.onEvent?(.speech(.partial, text: "Make it"))
        #expect(rig.session.transcript == "Make it")
        switch how {
        case "mute": rig.session.setMicrophone(on: false)
        case "stop": rig.session.stop()
        case "password": rig.session.passwordField(focused: true)
        case "connection": rig.server.onEvent?(.connection(up: false))
        default: rig.server.onEvent?(.speech(.ended, text: "Make it"))
        }
        #expect(spoken(core) == ["started", "partial", "ended"])
        rig.server.onEvent?(.speech(.partial, text: "Make it blue"))
        rig.server.onEvent?(.speech(.ended, text: "Make it blue"))
        #expect(spoken(core) == ["started", "partial", "ended"], "the rest of that sentence opens nothing")
        #expect(rig.session.transcript.isEmpty)
    }

    @Test(arguments: CoreChoice.available) func aRequestNobodyAnswersTurnsTheScreenOff(_ core: CoreChoice) throws {
        let rig = Rig(try core.make())
        #expect(rig.session.isCapturing)
        rig.clock.advance(by: 9000)
        #expect(rig.session.isCapturing)
        rig.clock.advance(by: 1500)
        #expect(!rig.session.isCapturing && !rig.screen.isOn)
    }

    @Test func theNumberOfALookGoesBackWithItsAnswer() {
        let core = Recorder()
        core.answers["action"] = #"[{"effect":"check_target","id":"a","check":7,"display":1,"x":10,"y":10}]"#
        let rig = Rig(core)
        rig.server.click("a", on: "Bar")
        rig.clock.advance(by: 2000)
        #expect(core.events.first { $0["event"] == "target_checked" }?["check"] == 7)
    }

    @Test func pointerIsSentAtMostTwentyTimesASecondAndOnceAtRest() {
        let rig = Rig(StandInCore())
        rig.server.task()
        for step in 0..<100 {
            rig.session.pointer(at: ScreenPoint(x: Double(step), y: 5), display: 1)
            rig.clock.advance(by: 10)
        }
        rig.clock.advance(by: 100)
        let pointers = rig.server.sent.filter { $0.track == "maximus.pointer" }
        #expect((15...21).contains(pointers.count))
        #expect(pointers.last?.payload["x"] == 99)
        rig.session.stop()
        rig.session.pointer(at: ScreenPoint(x: 1, y: 1), display: 1)
        rig.clock.advance(by: 100)
        #expect(rig.server.sent.filter { $0.track == "maximus.pointer" }.count == pointers.count)
    }

    @Test func resumeTokenGoesOnlyToTheCore() {
        let rig = Rig(StandInCore())
        rig.server.onEvent?(.ready(["v": 1, "epoch": 0, "resume": "secret-token", "resumed": false]))
        rig.server.onEvent?(.connection(up: false))
        rig.server.onEvent?(.connection(up: true))
        #expect(rig.server.sent.last { $0.track == "maximus.hello" }?.payload["resume"] == "secret-token")
        #expect(!rig.session.log.joined().contains("secret-token"))
    }
}
