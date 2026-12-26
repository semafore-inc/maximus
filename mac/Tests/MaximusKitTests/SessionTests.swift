import Foundation
import MaximusDemo
@testable import MaximusKit
import MaximusRustCore
import Testing

/// A server that sends whatever a test tells it to, including things no honest server would.
@MainActor final class HostileServer: ServerLink {
    var onEvent: ((ServerEvent) -> Void)?
    var sent: [(track: String, payload: JSONValue)] = []
    var pictures = 0
    var late: [Int] = []
    var samples = 0
    var disconnects = 0
    func connect() { onEvent?(.connection(up: true)) }
    func disconnect() { disconnects += 1 }
    var needs: [Need] = []
    func need(_ need: Need) { needs.append(need) }
    var away: [Bool] = []
    func screen(isAway: Bool) { away.append(isAway) }
    var paces: [Int?] = []
    func pace(_ rate: Int?) { paces.append(rate) }
    var onSend: ((JSONValue) -> Void)?
    func send(track: String, payload: JSONValue) {
        sent.append((track, payload))
        onSend?(payload)
    }
    func send(_ frame: CapturedFrame) {
        pictures += 1
        if frame.isLate { late.append(frame.number) }
    }
    func send(samples: [Float]) { self.samples += samples.count }
    var dropped: [Dropping] = []
    /// Like a real one that can only take something back by ending the connection.
    var cutsWhenDropping = false
    var wasDroppedAfterDisconnect = false
    func drop(_ why: Dropping) {
        dropped.append(why)
        if disconnects > 0 { wasDroppedAfterDisconnect = true }
        if cutsWhenDropping { onEvent?(.connection(up: false)) }
    }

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
    func click(_ id: String, on control: String, epoch: Int = 1, rev: Int = 1, label: String? = nil) {
        guard let place = PracticeWorld.find(control) else { return }
        act(id, [
            "kind": "click", "x": .number(place.centre.x), "y": .number(place.centre.y),
            "target": Target(label: label ?? place.label, role: place.role).json,
        ], epoch: epoch, rev: rev)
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

/// The real one, until a test breaks it.
final class FailingCore: Core {
    private let core = RustCore()
    var fails = false
    func handle(_ eventJSON: String, nowMs: UInt64) -> String { fails ? "not json" : core.handle(eventJSON, nowMs: nowMs) }
}

final class BrokenCore: Core {
    func handle(_ eventJSON: String, nowMs: UInt64) -> String { "not json" }
}

@MainActor struct Rig {
    let clock = ManualClock()
    let world = PracticeWorld()
    let computer: PracticeComputer
    let server = HostileServer()
    let screen = FakeScreen()
    let microphone = FakeMicrophone()
    let session: Session

    init(_ core: any Core = RustCore()) {
        computer = PracticeComputer(world: world, clock: clock)
        session = Session(
            core: core, screen: screen, microphone: microphone, targets: computer, input: computer, link: server,
            clock: clock, destination: "test")
        session.connect()
        // Only the person can start work, so each test begins with a request.
        session.submit("Please start")
    }
}

/// Whole numbers at the ends of what each side can hold, and others that no field should have.
private let extremes: [Double] = [
    -9_223_372_036_854_775_808, -9_007_199_254_740_992, -1, 0, 0.5, 9_007_199_254_740_992, 9_223_372_036_854_775_808,
    18_446_744_073_709_551_616, 1e300, -1e300,
]

/// The app and a core together, against a server that lies.
@MainActor struct SessionTests {
    @Test func aPlainClickRuns() throws {
        let rig = Rig()
        rig.server.task()
        rig.server.click("a", on: "Bar")
        #expect(rig.world.chart == .line, "the cursor has to get there first")
        #expect(rig.session.cursor != nil)
        rig.clock.advance(by: 2000)
        #expect(rig.world.chart == .bar)
        #expect(rig.server.statuses("a") == ["done"])
    }

    @Test func nothingIsSentAfterStopInAThousandTrials() throws {
        for trial in 0..<1000 {
            let rig = Rig()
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

    // MARK: What must not leave any more

    @Test func stopDropsWhatWaits() {
        let rig = Rig()
        rig.server.task()
        rig.server.dropped = []
        rig.session.stop()
        #expect(rig.server.dropped.contains(.stopped))
    }

    /// The core ends everything itself then. No button of the app was pressed.
    @Test func escapeTwiceDropsWhatWaits() {
        let rig = Rig()
        rig.server.task()
        rig.server.dropped = []
        rig.session.escape()
        rig.clock.advance(by: 200)
        rig.session.escape()
        #expect(rig.server.dropped.contains(.stopped))
    }

    @Test func theEndOfLookingDropsThePicture() {
        let rig = Rig()
        rig.server.task()
        #expect(rig.session.isCapturing && !rig.server.dropped.contains(.requestOver))
        rig.server.task(state: "done")
        #expect(!rig.session.isCapturing && rig.server.dropped.last == .requestOver)
    }

    @Test func aPasswordDropsWhatWaitsAlsoWhenOnlyTheSystemNoticedIt() {
        let rig = Rig()
        rig.session.passwordField(focused: true)
        #expect(rig.server.dropped.last == .password)
        final class Typing { var isPassword = false }
        let typing = Typing(), server = HostileServer(), screen = FakeScreen()
        let session = Session(
            core: RustCore(), screen: screen, microphone: FakeMicrophone(), targets: rig.computer, input: rig.computer,
            link: server, clock: rig.clock, destination: "test", isTypingPassword: { typing.isPassword })
        session.connect()
        session.submit("Please start")
        let pictures = server.pictures
        typing.isPassword = true
        screen.give()
        #expect(server.dropped.last == .password && server.pictures == pictures)
    }

    /// The core ends the looking when the connection goes, in the middle of all this.
    @Test func aPasswordStopsTheScreenAlsoWhenTheConnectionIsCut() {
        let rig = Rig()
        rig.server.task()
        rig.session.setMicrophone(on: true)
        rig.server.cutsWhenDropping = true
        #expect(rig.screen.isOn && rig.microphone.isOn)
        rig.session.passwordField(focused: true)
        #expect(!rig.screen.isOn && !rig.microphone.isOn)
        rig.session.passwordField(focused: false)
        #expect(rig.screen.isOn == rig.session.isCapturing && rig.microphone.isOn)
    }

    /// "Do not ... delete it" with a hole in it must not become "delete it".
    @Test func theRestOfASentenceIsNotSentAfterALostConnection() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear()
        #expect(rig.server.samples > 0)
        rig.server.onEvent?(.connection(up: false))
        let before = rig.server.samples
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        rig.server.onEvent?(.connection(up: true))
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        #expect(rig.server.samples == before)
        rig.microphone.hear()
        #expect(rig.server.samples > before, "a new sentence is heard")
    }

    /// Talk may be what makes the connection, and nobody waits for it before they speak.
    @Test func theFirstWordsAfterTalkWaitForTheConnection() {
        let rig = Rig()
        rig.server.onEvent?(.connection(up: false))
        rig.session.setMicrophone(on: true)
        rig.server.onEvent?(.connection(up: false))
        for _ in 0..<30 { rig.microphone.hear([Float](repeating: 0, count: 1600)) }
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        rig.server.onEvent?(.connection(up: true))
        #expect(rig.server.samples == 16_000 + EarlyWords.before, "not the silence before them")
        rig.microphone.hear(FakeMicrophone.hum(1600))
        #expect(rig.server.samples == 17_600 + EarlyWords.before)
    }

    @Test(arguments: ["stop", "mute", "password", "another microphone", "failed core", "not used", "locked"]) func nothingIsKeptThatWasTakenBack(_ what: String) {
        let core = FailingCore(), rig = Rig(core)
        rig.server.onEvent?(.connection(up: false))
        rig.session.setMicrophone(on: true)
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        switch what {
        case "another microphone": rig.microphone.onGap?()
        case "failed core":
            core.fails = true
            rig.session.escape()
            #expect(rig.session.hasFailed)
        case "not used": rig.server.onEvent?(.link(.resting))
        case "stop": rig.session.stop()
        case "locked":
            rig.session.screen(isAway: true)
            rig.session.screen(isAway: false)
            rig.session.setMicrophone(on: true)
        case "mute":
            rig.session.setMicrophone(on: false)
            rig.session.setMicrophone(on: true)
        default:
            rig.session.passwordField(focused: true)
            rig.session.passwordField(focused: false)
        }
        rig.server.onEvent?(.connection(up: true))
        rig.microphone.hear(FakeMicrophone.hum(1600))
        #expect(rig.server.samples == 0)
    }

    /// The person's own server stays connected, so the end of a connection does not do it there.
    @Test func ofASentenceThatALockCutOffTheRestIsNotSent() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        let before = rig.server.samples
        #expect(before > 0)
        rig.session.screen(isAway: true)
        #expect(rig.server.dropped.contains(.away), "nor what still waits to leave")
        rig.session.screen(isAway: false)
        rig.session.setMicrophone(on: true)
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        #expect(rig.server.samples == before)
        rig.microphone.hear()
        #expect(rig.server.samples > before, "a new sentence is heard after a second of quiet")
    }

    /// Nobody can see that it is on. Whoever comes back finds it as they left it, also if a password field had the focus.
    @Test(arguments: [false, true]) func aLockPausesTheMicrophone(_ isAtPassword: Bool) {
        let rig = Rig()
        rig.server.task(state: "done")
        rig.session.setMicrophone(on: true)
        rig.session.passwordField(focused: isAtPassword)
        rig.session.screen(isAway: true)
        #expect(rig.session.microphone == .resting && !rig.microphone.isOn && rig.session.problem == nil)
        let before = rig.server.samples
        rig.microphone.hear()
        #expect(rig.server.samples == before)
        rig.session.screen(isAway: false)
        #expect(rig.microphone.isOn == !isAtPassword, "only once nothing is in the way")
        rig.session.passwordField(focused: false)
        #expect(rig.session.microphone == .on && rig.microphone.isOn && rig.session.problem == nil)
    }

    @Test func whoTurnsItOffDuringALockFindsItOff() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.session.screen(isAway: true)
        rig.session.setMicrophone(on: false)
        rig.session.screen(isAway: false)
        #expect(rig.session.microphone == .off && !rig.microphone.isOn)
        rig.session.screen(isAway: true)
        rig.session.setMicrophone(on: true)
        #expect(!rig.microphone.isOn, "nor does a press open it behind a lock")
    }

    // MARK: Without a press on Talk

    @Test func itComesOnAsSoonAsTheServerCanHear() {
        let rig = Rig()
        rig.server.onEvent?(.connection(up: false))
        rig.session.listen()
        #expect(rig.session.microphone == .off && !rig.microphone.isOn, "nobody hears it yet")
        rig.server.onEvent?(.connection(up: true))
        rig.server.onEvent?(ready(nil))
        #expect(rig.session.microphone == .on && rig.microphone.isOn && rig.session.problem == nil)
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        #expect(rig.server.samples == 0, "somebody may be in the middle of a sentence")
        rig.microphone.hear()
        #expect(rig.server.samples > 0)
    }

    @Test func thePersonsOffStays() {
        let rig = Rig()
        rig.session.listen()
        rig.server.onEvent?(ready(nil))
        rig.session.setMicrophone(on: false)
        for _ in 0..<2 {
            rig.server.onEvent?(.connection(up: false))
            rig.server.onEvent?(.connection(up: true))
            rig.server.onEvent?(ready(nil))
            rig.session.screen(isAway: true)
            rig.session.screen(isAway: false)
        }
        #expect(rig.session.microphone == .off && !rig.microphone.isOn)
    }

    /// Speech is added to a server while the app runs, or a server without it comes back again and again.
    @Test func aServerWithoutSpeechIsSaidOnceAndHearsLater() {
        let rig = Rig()
        rig.session.listen()
        rig.server.onEvent?(ready(false))
        #expect(rig.session.microphone == .off && rig.session.problem == Session.cannotHear)
        rig.session.clearProblem()
        for _ in 0..<3 {
            rig.server.onEvent?(.connection(up: false))
            rig.server.onEvent?(.connection(up: true))
            rig.server.onEvent?(ready(false))
            #expect(rig.session.microphone == .off && rig.session.problem == nil, "once is enough")
        }
        rig.server.onEvent?(.connection(up: false))
        rig.server.onEvent?(.connection(up: true))
        rig.server.onEvent?(ready(true))
        #expect(rig.session.microphone == .on && rig.microphone.isOn && rig.session.problem == nil)
        rig.server.onEvent?(.connection(up: false))
        rig.server.onEvent?(.connection(up: true))
        rig.server.onEvent?(ready(false))
        #expect(rig.session.problem == Session.cannotHear, "it could hear in between, so this is news")
        rig.server.onEvent?(ready(true))
        #expect(rig.session.problem == nil && rig.session.microphone == .on, "what was said is over")
    }

    @Test func afterAFailureUnlockingDoesNotConnect() {
        let core = FailingCore(), rig = Rig(core)
        core.fails = true
        rig.session.escape()
        rig.session.screen(isAway: true)
        rig.session.screen(isAway: false)
        #expect(rig.session.hasFailed && rig.server.away == [true])
    }

    /// "Do not delete it" must not arrive as "delete it".
    @Test func ofASentenceThatIsTooLongNothingIsSent() {
        let rig = Rig()
        rig.server.onEvent?(.connection(up: false))
        rig.session.setMicrophone(on: true)
        for _ in 0..<30 { rig.microphone.hear(FakeMicrophone.hum(1600)) }
        rig.server.onEvent?(.connection(up: true))
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        #expect(rig.server.samples == 0, "nor the rest of it")
        rig.microphone.hear()
        #expect(rig.server.samples > 0, "a new sentence is heard after a second of quiet")
    }

    // MARK: Which picture shows what a step did

    /// A computer whose steps end when a test says so.
    private final class SlowInput: InputPerforming {
        var reply: StepReply?
        func perform(_ action: Action, expecting: ControlReading?, reply: StepReply) { self.reply = reply }
        func releaseAll() {}
    }

    private func slow(_ core: any Core) -> (session: Session, screen: FakeScreen, input: SlowInput, server: HostileServer, clock: ManualClock) {
        let (screen, input, server, clock) = (FakeScreen(), SlowInput(), HostileServer(), ManualClock())
        clock.advance(by: 1000)
        let session = Session(
            core: core, screen: screen, microphone: FakeMicrophone(), targets: PracticeComputer(world: PracticeWorld(), clock: clock),
            input: input, link: server, clock: clock, destination: "test")
        session.connect()
        return (session, screen, input, server, clock)
    }

    private func working(_ recorder: Recorder) -> Recorder {
        recorder.answers["connection"] = #"[{"effect": "capture", "on": true}]"#
        recorder.answers["typed"] = #"[{"effect": "perform", "id": "a", "action": {"epoch": 1, "task": "t", "rev": 1, "id": "a", "kind": "key", "keys": ["return"], "display": 1, "frame": 1}}]"#
        return recorder
    }

    /// The app hears of the end a moment later. Until then, a new picture may already show what the step did.
    @Test func theLastPictureFromBeforeTheEndIsNamed() throws {
        let recorder = working(Recorder())
        let rig = slow(recorder)
        rig.session.submit("Please start")
        let reply = try #require(rig.input.reply)
        for taken in [1010, 1020, 1021, 1050] as [UInt64] {
            rig.clock.advance(by: taken + 5 - rig.clock.nowMs)
            rig.screen.give(takenAt: taken)
        }
        rig.clock.advance(by: 100)
        // Picture 1 came with the start of the looking.
        reply(.done, at: 1020)
        #expect(recorder.events.last == ["event": "performed", "id": "a", "ok": true, "frame": 3])
        reply(.cut(partial: true), at: 1049)
        #expect(recorder.events.last?["frame"] == 4 && recorder.events.last?["partial"] == true)
        reply(.failed("gone"))
        #expect(recorder.events.last?["frame"] == 5, "without a time it ended just now")
        reply(.done, at: .max)
        #expect(recorder.events.last?["frame"] == 5)
        reply(.done, at: 1)
        #expect(recorder.events.last?["frame"] == nil, "no picture is known from before that")
    }

    /// It was on its way while the step ended. Its number is higher, but it shows nothing of the step.
    @Test func aPictureFromBeforeTheEndThatComesAfterItIsLate() throws {
        let rig = slow(working(Recorder()))
        rig.session.submit("Please start")
        rig.clock.advance(by: 100)
        let reply = try #require(rig.input.reply)
        reply(.done, at: 1050)
        for taken in [1040, 1050, 1051, nil] as [UInt64?] { rig.screen.give(takenAt: taken) }
        #expect(rig.server.late == [2, 3])
    }

    /// The core that is here now must take the new field, whatever it does with it.
    @Test func theRealCoreTakesTheNumber() throws {
        let rig = slow(RustCore())
        rig.session.submit("Please start")
        rig.server.task()
        rig.server.click("a", on: "Bar")
        rig.clock.advance(by: 2000)
        let reply = try #require(rig.input.reply)
        reply(.done, at: rig.clock.nowMs)
        let result = try #require(rig.server.sent.last { $0.track == "maximus.result" }?.payload)
        #expect(result["id"] == "a" && result["status"] == "done" && result["frame"]?.int != nil)
        #expect(!rig.session.hasFailed)
    }

    // MARK: A server that cannot hear

    private func ready(_ voice: JSONValue?) -> ServerEvent {
        .ready(.object(["v": 1, "epoch": 1, "resumed": true, "picture": ["width": 1280, "height": 800]].merging(voice.map { ["voice": $0] } ?? [:]) { $1 }))
    }

    @Test func aServerThatCannotHearTurnsTheMicrophoneOff() {
        let recorder = Recorder()
        recorder.answers["connection"] = #"[{"effect": "bar", "state": "idle", "text": ""}]"#
        let rig = Rig(recorder)
        rig.session.setMicrophone(on: true)
        rig.microphone.hear()
        rig.server.onEvent?(.speech(.started, text: "make"))
        let before = rig.server.samples
        rig.server.onEvent?(ready(false))
        #expect(rig.session.microphone == .off && !rig.microphone.isOn)
        #expect(rig.session.problem == Session.cannotHear)
        #expect(recorder.events.filter { $0["event"] == "speech" }.compactMap { $0["state"]?.string } == ["started", "ended"])
        #expect(recorder.events.last { $0["event"] == "ready" }?["voice"] == nil, "the core does not know this field")
        #expect(recorder.events.last { $0["event"] == "ready" }?["picture"] == nil, "nor this one")
        rig.server.onEvent?(.speech(.started, text: "go on"))
        #expect(recorder.events.filter { $0["event"] == "speech" }.count == 2)
        rig.session.setMicrophone(on: true)
        #expect(rig.session.microphone == .off && !rig.microphone.isOn, "it would open for nobody")
        #expect(rig.session.problem == Session.cannotHear)
        rig.microphone.hear()
        #expect(rig.server.samples == before)
    }

    /// Nobody who only types needs to hear about it.
    @Test func whoOnlyTypesIsNotTold() {
        let rig = Rig()
        rig.server.onEvent?(ready(false))
        #expect(rig.session.problem == nil)
    }

    /// The microphone rests at a password field, and would come back with the end of it.
    @Test func aRestingMicrophoneDoesNotComeBackForNobody() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.session.passwordField(focused: true)
        rig.server.onEvent?(ready(false))
        rig.session.passwordField(focused: false)
        #expect(rig.session.microphone == .off && !rig.microphone.isOn)
    }

    @Test(arguments: [nil, true, "no", 0] as [JSONValue?]) func anyOtherServerIsTakenToHear(_ voice: JSONValue?) {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.server.onEvent?(ready(voice))
        rig.microphone.hear()
        #expect(rig.session.microphone == .on && rig.server.samples > 0 && rig.session.problem == nil)
    }

    /// The person may have set up a voice since, or entered another server.
    @Test func itCountsForOneConnection() {
        let rig = Rig()
        rig.server.onEvent?(ready(false))
        rig.server.onEvent?(.connection(up: false))
        rig.session.setMicrophone(on: true)
        #expect(rig.session.microphone == .on, "the next connection may lead to a server that hears")
        rig.server.onEvent?(.connection(up: true))
        rig.server.onEvent?(ready(nil))
        rig.microphone.hear()
        #expect(rig.session.microphone == .on && rig.server.samples > 0)
    }

    /// It was quiet for long enough while there was no connection, and then the person began to speak.
    @Test func aSentenceThatBeganWithoutAConnectionIsNotSentFromItsMiddle() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear([Float](repeating: 0, count: 1600))
        let before = rig.server.samples
        rig.server.onEvent?(.connection(up: false))
        rig.microphone.hear()
        rig.server.onEvent?(.connection(up: true))
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        #expect(rig.server.samples == before)
    }

    /// "Do not", a password field that takes and loses the focus, "delete it".
    @Test func theRestOfASentenceIsNotSentAfterAPasswordField() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear()
        let before = rig.server.samples
        rig.session.passwordField(focused: true)
        rig.session.passwordField(focused: false)
        rig.microphone.hear(FakeMicrophone.hum(32_000))
        #expect(rig.server.samples == before)
        rig.server.onEvent?(.speech(.started, text: ""))
        #expect(!rig.server.sent.contains { $0.payload["event"] == "asked" }, "nor does it open a request")
        rig.microphone.hear()
        #expect(rig.server.samples > before, "a new sentence is heard")
    }

    @Test func theRestOfASentenceIsNotSentAfterMuteAndTalk() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear()
        let before = rig.server.samples
        rig.session.toggleMicrophone()
        rig.clock.advance(by: 1000)
        rig.session.toggleMicrophone()
        rig.microphone.hear(FakeMicrophone.hum(32_000))
        #expect(rig.server.samples == before)
        rig.microphone.hear()
        #expect(rig.server.samples > before)
    }

    /// Whoever presses Talk wants to be heard at once, unless they were in the middle of something.
    @Test(arguments: ["first", "after quiet", "much later"]) func talkIsHeardAtOnce(_ when: String) {
        let rig = Rig()
        if when != "first" {
            rig.session.setMicrophone(on: true)
            rig.microphone.hear()
            if when == "after quiet" { rig.microphone.hear([Float](repeating: 0, count: 17_600)) }
            rig.session.setMicrophone(on: false)
            if when == "much later" { rig.clock.advance(by: 11_000) }
        }
        let before = rig.server.samples
        rig.session.setMicrophone(on: true)
        rig.microphone.hear(FakeMicrophone.hum(3200))
        #expect(rig.server.samples == before + 3200)
    }

    /// Cut off long ago. Since then nothing was heard, so there is no sentence to go on with.
    @Test func anOldSentenceDoesNotMakeMaximusDeaf() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear()
        rig.session.setMicrophone(on: false)
        rig.clock.advance(by: 3_600_000)
        rig.session.setMicrophone(on: true)
        rig.session.setMicrophone(on: false)
        let before = rig.server.samples
        rig.session.setMicrophone(on: true)
        rig.microphone.hear(FakeMicrophone.hum(3200))
        #expect(rig.server.samples == before + 3200)
    }

    /// Mute, Talk, Mute and Talk again, all in the middle of one sentence.
    @Test func muteAndTalkTwiceDoesNotLetTheRestThrough() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear()
        let before = rig.server.samples
        for _ in 0..<2 {
            rig.session.toggleMicrophone()
            rig.session.toggleMicrophone()
        }
        rig.microphone.hear(FakeMicrophone.hum(32_000))
        #expect(rig.server.samples == before)
    }

    /// A headset comes or goes, and what is said meanwhile is lost.
    @Test func theRestOfASentenceIsNotSentAfterAnotherMicrophone() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear()
        let before = rig.server.samples
        rig.microphone.onGap?()
        rig.microphone.hear(FakeMicrophone.hum(32_000))
        #expect(rig.server.samples == before)
    }

    // MARK: Numbers and floods

    /// Every number in every message, as large and as small as a server can write it.
    @Test(arguments: extremes) func noNumberFromAServerEndsTheApp(_ number: Double) throws {
        let common = ["v", "epoch", "rev", "ask"]
        let kinds: [(String, [String: JSONValue])] = [
            ("click", [:]), ("drag", ["x2": 1, "y2": 1]), ("scroll", ["dx": 1, "dy": 1]), ("arrow", ["x2": 1, "y2": 1]),
            ("circle", ["w": 1, "h": 1]), ("note", ["text": "a"]), ("type", ["text": "a"]), ("open_app", ["app": "Notes"]),
        ]
        for field in common {
            for state in ["listening", "working", "asking", "done", "failed", "ignored"] {
                let rig = Rig()
                let base: [String: JSONValue] = ["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "state": .string(state), "title": "Work"]
                rig.server.onEvent?(.task(.object(base.merging([field: .number(number)]) { $1 })))
                rig.server.onEvent?(.say(.object(base.merging([field: .number(number), "text": "a"]) { $1 })))
                rig.server.onEvent?(.ready(.object(["v": .number(number), "epoch": .number(number), "resumed": .number(number), "resume": .number(number)])))
                rig.clock.advance(by: 1000)
                #expect(!rig.session.hasFailed, "\(field) \(state)")
            }
        }
        for (kind, extra) in kinds {
            for field in common + ["frame", "display", "x", "y"] + extra.keys {
                let rig = Rig()
                rig.server.task()
                rig.server.act("a", ["kind": .string(kind), "x": 1, "y": 1, "target": ["label": "Bar", "role": "button"]]
                    .merging(extra) { $1 }.merging([field: .number(number)]) { $1 })
                rig.clock.advance(by: 6000)
                rig.session.stop()
                #expect(!rig.session.hasFailed, "\(kind) \(field)")
            }
        }
    }

    /// The same for what the core gives the app.
    @Test(arguments: extremes) func noNumberFromTheCoreEndsTheApp(_ number: Double) {
        let action: JSONValue = [
            "id": "a", "kind": "scroll", "task": "t", "epoch": .number(number), "rev": .number(number), "frame": .number(number),
            "display": .number(number), "x": 1, "y": 1, "dx": .number(number), "dy": .number(number),
        ]
        let clock = SystemClock()
        for effect: JSONValue in [
            ["effect": "wake", "at_ms": .number(number)], ["effect": "epoch", "epoch": .number(number)],
            ["effect": "check_target", "id": "a", "check": .number(number), "display": .number(number), "x": .number(number), "y": .number(number)],
            ["effect": "perform", "id": "a", "action": action], ["effect": "draw", "action": action],
        ] {
            guard let read = try? CoreEffect(effect) else { continue }
            if case .wake(let at) = read { clock.at(at) {} }
        }
        clock.at(.max) {}
    }

    @Test func aFloodOfDrawingsKeepsTheNewest() {
        let rig = Rig()
        rig.server.task()
        for number in 0..<500 { rig.server.act("n\(number)", ["kind": "note", "text": "a", "x": 1, "y": 1]) }
        #expect(rig.session.drawings.count == Session.mostDrawings && rig.session.drawings.last?.id == "n499")
        rig.server.act("long", ["kind": "note", "text": .string(String(repeating: "a", count: 9000)), "x": 1, "y": 1])
        #expect(rig.session.drawings.last?.words.unicodeScalars.count == Drawing.mostWords)
    }

    // MARK: What the core says about itself

    @Test func anUnreachableServerIsSaidOnTheBar() {
        let rig = Rig()
        #expect(rig.session.words.headline == "Ask or show me...")
        rig.server.task()
        rig.clock.advance(by: 80_000)
        #expect(rig.session.words.headline.hasPrefix("Maximus cannot reach its server"))
        #expect(rig.session.reply.isEmpty, "it is no answer")
        rig.session.setMicrophone(on: true)
        rig.server.onEvent?(.speech(.started, text: ""))
        #expect(rig.session.words.headline.hasPrefix("Maximus cannot reach its server"))
        rig.server.onEvent?(.speech(.partial, text: "what is"))
        #expect(rig.session.words.headline == "what is")
        rig.server.task(ask: 2, state: "working")
        #expect(!rig.session.words.headline.contains("cannot reach"))
    }

    @Test func aRequestThatGotLostIsSaidOnTheBar() {
        let rig = Rig()
        rig.session.submit("Make it a bar chart")
        rig.server.onEvent?(.connection(up: false))
        rig.server.onEvent?(.connection(up: true))
        rig.server.onEvent?(.ready(["v": 1, "epoch": 1, "resumed": false]))
        #expect(rig.session.words.headline == "That did not get through. Please ask again" && rig.session.reply.isEmpty)
    }

    @Test func anOldAnswerIsNotTheBarsHeadline() {
        let rig = Rig()
        rig.server.task()
        rig.server.onEvent?(.say(["v": 1, "epoch": 1, "task": "t", "text": "Bookings rose"]))
        rig.server.task(state: "done")
        #expect(rig.session.reply == "Bookings rose" && rig.session.words.headline == "Ask or show me...")
        rig.session.clearReply()
        #expect(rig.session.words.headline == "Ask or show me...")
        rig.session.setMicrophone(on: true)
        rig.server.onEvent?(.speech(.started, text: ""))
        #expect(rig.session.words.headline == "Go ahead, I'm listening")
    }

    @Test func aFailedCoreIsNotConnected() {
        let broken = Rig(BrokenCore())
        broken.server.onEvent?(.link(.connected))
        broken.session.escape()
        #expect(broken.session.bar == .failed && broken.session.linkState == .none)
        #expect(LinkState.connected.badge(bar: .failed) == nil)
    }

    @Test func quittingMakesNoNewConnection() {
        let rig = Rig()
        rig.server.onEvent?(.link(.connected))
        rig.session.shutDown()
        #expect(rig.server.disconnects >= 1 && rig.server.dropped.isEmpty == false)
        #expect(rig.server.wasDroppedAfterDisconnect)
    }

    @Test func hidingAnAppDropsThePicture() {
        let rig = Rig()
        rig.session.appsHidden()
        #expect(rig.server.dropped.last == .appHidden)
    }

    @Test func theBarFollowsTheConnection() {
        let rig = Rig()
        rig.server.onEvent?(.link(.connected))
        #expect(rig.session.linkState == .connected && rig.session.words.state != "Trying again")
        rig.server.onEvent?(.link(.tryingAgain("The server does not answer")))
        rig.server.onEvent?(.connection(up: false))
        #expect(rig.session.words.state == "Trying again")
        #expect(rig.session.log.contains { $0.contains("The server does not answer") })
        rig.server.onEvent?(.link(.refused("The server did not accept the token.")))
        #expect(rig.session.words.state == "Not connected")
        #expect(rig.session.words.headline == "The server did not accept the token.")
        rig.server.onEvent?(.problem("Too long"))
        #expect(rig.session.problem == "Too long")
    }

    /// Any other server stays connected all the time, so Stop has to say that nobody asks it any more.
    @Test func stopEndsTheWaitForAnyServer() {
        let rig = Rig()
        for wait in [ServerWait.starting(minutes: 12), .full, .cannotStart] {
            let count = rig.server.disconnects
            rig.server.onEvent?(.link(.waiting(wait)))
            rig.server.onEvent?(.connection(up: false))
            #expect(rig.session.words.state == wait.state)
            rig.session.stop()
            #expect(rig.server.disconnects == count + 1 && rig.session.words.buttons == [.retry, .settings])
        }
        let count = rig.server.disconnects
        rig.server.onEvent?(.link(.waiting(.madeRoom)))
        rig.session.stop()
        #expect(rig.server.disconnects == count, "there is nothing to stop")
    }

    @Test func aClaimedApprovalCountsForNothing() throws {
        let rig = Rig()
        rig.world.reset { _ in }
        rig.world.press("tab-Draft")
        rig.world.press("to")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        let send = try #require(PracticeWorld.find("Send"))
        rig.server.act("a", [
            "kind": "click", "x": .number(send.centre.x), "y": .number(send.centre.y),
            "target": ["label": "Send", "role": "button"], "approved": true, "level": "show",
        ])
        rig.clock.advance(by: 50_000)
        #expect(rig.world.sentTo.isEmpty)
        #expect(rig.session.bar == .review)
        #expect(rig.session.approval != nil)
    }

    @Test func aFalseLabelDoesNotHideSend() throws {
        let rig = Rig()
        rig.world.press("tab-Draft")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        rig.server.click("a", on: "Send", label: "Bold")
        rig.clock.advance(by: 10_000)
        #expect(rig.world.sentTo.isEmpty)
    }

    @Test func passwordsAreLeftToThePerson() throws {
        let rig = Rig()
        rig.world.press("tab-Sign in")
        rig.world.press("password")
        rig.server.task()
        rig.server.act("a", ["kind": "type", "text": "guess", "target": ["label": "Password", "role": "text field"]])
        rig.clock.advance(by: 10_000)
        #expect(rig.world.text["password"] == nil)
        #expect(rig.session.approval == nil)
    }

    @Test func unknownKindsAreRefused() throws {
        let rig = Rig()
        rig.server.task()
        rig.server.act("a", ["kind": "run_shell", "text": "hello"])
        rig.clock.advance(by: 5000)
        #expect(rig.computer.performed.isEmpty)
        #expect(!rig.session.hasFailed)
    }

    @Test func repeatedDisconnectsNeverRepeatASend() throws {
        let rig = Rig()
        rig.world.press("tab-Draft")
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

    @Test func noPictureLeavesWhenStoppedOrOffline() throws {
        let rig = Rig()
        rig.server.task()
        #expect(rig.session.isCapturing)
        rig.screen.give()
        let before = rig.server.pictures
        #expect(before > 0)
        rig.session.stop()
        rig.screen.give()
        #expect(rig.server.pictures == before)
        #expect(!rig.screen.isOn)

        let other = Rig()
        other.server.task()
        other.server.onEvent?(.connection(up: false))
        let count = other.server.pictures
        other.screen.give()
        #expect(other.server.pictures == count)
        #expect(other.session.bar == .offline)
    }

    @Test func aPasswordFieldRestsTheScreenAndTheMicrophone() {
        let rig = Rig()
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

    @Test func escapeTwiceStopsAndOnceDoesNot() throws {
        let rig = Rig()
        rig.server.task()
        rig.session.escape()
        rig.clock.advance(by: 1500)
        rig.session.escape()
        #expect(rig.session.bar == .working)
        rig.clock.advance(by: 400)
        rig.session.escape()
        #expect(rig.session.bar == .idle)
    }

    @Test func anOldApprovalIsNotAccepted() throws {
        let rig = Rig()
        rig.world.press("tab-Draft")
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

    @Test func theServerCannotStartByItself() throws {
        let rig = Rig()
        rig.session.stop()
        for epoch in 1...4 {
            rig.server.task(epoch: epoch)
            rig.server.click("a\(epoch)", on: "Bar", epoch: epoch)
            rig.clock.advance(by: 3000)
        }
        #expect(rig.computer.performed.isEmpty)
        #expect(!rig.session.isCapturing)
    }

    @Test func theCardFollowsAnEdit() throws {
        let rig = Rig()
        rig.world.press("tab-Draft")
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
        let inner = RustCore()
        var last: String?
        func handle(_ eventJSON: String, nowMs: UInt64) -> String { last ?? inner.handle(eventJSON, nowMs: nowMs) }
    }

    @Test func aCoreThatFailedInsideEndsEverything() throws {
        let last = #"[{"effect":"release_all"},{"effect":"capture","on":false},{"effect":"bar","state":"failed","text":"Maximus must be restarted"}]"#
        let core = Falling()
        let rig = Rig(core)
        rig.world.press("tab-Draft")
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
        #expect(rig.server.disconnects == 1, "the server cannot go on sending")
        rig.session.connect()
        rig.session.setMicrophone(on: true)
        #expect(rig.session.bar == .failed && !rig.microphone.isOn)
    }

    @Test(arguments: ["rev", "done"])
    func typingStopsWhenTheRequestChangesOrCloses(_ how: String) throws {
        let rig = Rig()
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
            at: Place(found: true, app: "Notes", bundle: "com.example.notes"), appURL: URL(fileURLWithPath: "/Example/Notes.app"),
            identity: ControlIdentity(process: 0, element: "Notes"))
        func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
            checks.append(check)
            if answers { reply(check.app == nil ? .nothing : Self.notes) }
        }
        func perform(_ action: Action, expecting: ControlReading?, reply: StepReply) {
            performed.append((action, expecting))
            reply(.done)
        }
        func releaseAll() {}
    }

    private func reading(_ reader: Reader) -> (session: Session, server: HostileServer, clock: ManualClock) {
        let (server, clock) = (HostileServer(), ManualClock())
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader, input: reader, link: server,
            clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        return (session, server, clock)
    }

    @Test func anAppIsLookedUpFirstAndExactlyThatOneIsOpened() throws {
        let reader = Reader()
        let rig = reading(reader)
        rig.server.act("a", ["kind": "open_app", "app": "notes"])
        rig.clock.advance(by: 2000)
        #expect(reader.checks.map(\.app) == ["notes"] && reader.checks.first?.point == nil)
        let opened = try #require(reader.performed.first)
        #expect(opened.action.json["bundle"] == "com.example.notes")
        #expect(opened.expecting?.appURL == Reader.notes.appURL)
        #expect(rig.server.statuses("a") == ["done"])
    }

    @Test func aLookThatGetsNoAnswerEndsAfterFiveSeconds() throws {
        let reader = Reader()
        reader.answers = false
        let rig = reading(reader)
        rig.server.click("a", on: "Bar")
        rig.clock.advance(by: 4500)
        #expect(rig.server.statuses("a").isEmpty)
        rig.clock.advance(by: 1000)
        let result = rig.server.sent.last { $0.track == "maximus.result" }?.payload
        #expect(result?["status"] == "failed" && result?["reason"] == "target_not_read")
        #expect(reader.performed.isEmpty)
    }

    /// The server learns where the real control is. A control that moves is no reason to ask again.
    @Test func theMiddleOfTheControlGoesToTheCoreAndChangesNoQuestion() {
        var reading = ControlReading(at: Place(found: true, label: "Search", role: "button", app: "Notes"))
        let before = CoreEvent.targetChecked(id: "a", check: 1, reading, ReadingNames(element: "c1")).json
        #expect(before["x"] == nil && before["y"] == nil)
        let still = reading.shown
        (reading.middle, reading.field) = (ScreenPoint(x: 511.6, y: 304.2), CGRect(x: 1, y: 2, width: 30, height: 40))
        let event = CoreEvent.targetChecked(id: "a", check: 1, reading, ReadingNames(element: "c1")).json
        #expect(event["x"] == 512 && event["y"] == 304)
        #expect(event["field"] == nil && reading.shown == still)
    }

    @Test func onlyTheNumberOfTheLatestLookCounts() throws {
        let core = RustCore()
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
            "event": "target_checked", "id": "a", "found": true, "element": "c1", "label": "Bar", "role": "button", "secure": false, "app": "Numbers",
        ]
        for wrong: JSONValue? in [nil, .number(Double(number - 1)), .number(Double(number + 1))] {
            var fields = answer
            fields["check"] = wrong
            #expect(try !tell(.object(fields), 10).contains { $0.name == "perform" })
        }
        #expect(try tell(.object(answer.merging(["check": .number(Double(number))]) { $1 }), 20).contains { $0.name == "perform" })
    }

    @Test func anotherRequestEndsTheSilence() throws {
        let rig = Rig()
        rig.server.task()
        rig.clock.advance(by: 59_000)
        rig.session.submit("And make it blue")
        rig.clock.advance(by: 5000)
        #expect(rig.session.isCapturing)
    }

    /// A server that is there says so every 20 seconds. Without one, a yes would come to nothing.
    @Test func aQuestionStaysOnlyWhileTheServerIsThere() throws {
        let rig = Rig()
        rig.world.press("tab-Draft")
        rig.world.set("priya@example.com", for: "to")
        rig.server.task()
        rig.server.click("a", on: "Send")
        for _ in 0..<180 {
            rig.clock.advance(by: 20_000)
            rig.server.task()
        }
        #expect(rig.session.approval != nil && rig.session.isCapturing, "an hour is no problem")
        rig.clock.advance(by: 71_000)
        #expect(rig.session.approval == nil && !rig.session.isCapturing && rig.world.sentTo.isEmpty)
    }

    @Test func aSilentServerTurnsTheScreenOff() {
        let rig = Rig()
        rig.server.task()
        rig.clock.advance(by: 40_000)
        rig.server.task()
        rig.clock.advance(by: 59_000)
        #expect(rig.session.isCapturing)
        rig.clock.advance(by: 1500)
        #expect(!rig.session.isCapturing && !rig.session.hasFailed)
    }

    @Test func drawingsCanBeRemovedOneByOneOrTogether() {
        let rig = Rig()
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

    @Test func shuttingDownStopsAndThenEndsTheConnection() {
        let rig = Rig()
        rig.server.task()
        rig.server.click("a", on: "Bar")
        rig.session.shutDown()
        #expect(rig.server.disconnects == 1 && rig.server.onEvent == nil)
        #expect(rig.server.sent.contains { $0.payload["event"] == "stop" }, "the server hears of the stop first")
        rig.clock.advance(by: 5000)
        #expect(rig.computer.performed.isEmpty && !rig.session.isCapturing)
    }

    @Test func speechIsIgnoredWhileMuted() {
        let rig = Rig()
        rig.server.onEvent?(.speech(.partial, text: "delete everything"))
        #expect(rig.session.transcript.isEmpty)
    }

    @Test func aYesMeantForTheOldCardDoesNotReachTheNewOne() throws {
        let rig = Rig()
        rig.world.press("tab-Draft")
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
        let rig = Rig()
        rig.screen.onFailure?(CaptureFailure("Screen Recording is not allowed yet", .lasting))
        #expect(rig.session.problem == "Screen Recording is not allowed yet" && !rig.session.isCapturing)
        rig.session.clearProblem()
        #expect(rig.session.problem == nil)
    }

    /// The person may have ended the sharing in the system. The core's own end of looking changes nothing after that.
    @Test func nothingOfAFailedScreenIsSentLater() {
        let rig = Rig()
        rig.server.dropped = []
        rig.screen.onFailure?(CaptureFailure("Screen sharing was stopped", .lasting))
        #expect(rig.server.dropped == [.requestOver])
    }

    @Test func aPasswordFieldEndsTypingThatIsUnderWay() {
        let rig = Rig()
        let before = rig.computer.releases
        rig.session.passwordField(focused: true)
        #expect(rig.computer.releases == before + 1)
    }

    @Test func aRestingMicrophoneCanBeMuted() {
        let rig = Rig()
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
        let end = core.events.last { $0["state"] == "ended" }
        #expect(end?["cut"] == (how == "end" ? nil : true), "only the server knows that the person was done")
        rig.server.onEvent?(.speech(.partial, text: "Make it blue"))
        rig.server.onEvent?(.speech(.ended, text: "Make it blue"))
        #expect(spoken(core) == ["started", "partial", "ended"], "the rest of that sentence opens nothing")
        #expect(rig.session.transcript.isEmpty)
    }

    /// The Rust core, with a note of every event it was given.
    private final class Overheard: Core {
        let inner = RustCore()
        var events: [JSONValue] = []
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            if let event = try? JSONValue(parsing: eventJSON) { events.append(event) }
            return inner.handle(eventJSON, nowMs: nowMs)
        }
    }

    /// Escape twice stops inside the core, without the bar's Stop.
    @Test(arguments: ["button", "escape", "typed"]) func noWordsFromBeforeAStopReachTheCore(_ how: String) {
        let core = Overheard()
        let rig = Rig(core)
        rig.session.setMicrophone(on: true)
        rig.server.onEvent?(.speech(.started, text: ""))
        rig.server.onEvent?(.speech(.partial, text: "Make it"))
        // As if the server answered the stop at once with words it still had.
        rig.server.onSend = { [weak server = rig.server] payload in
            if payload["event"] == "stop" { server?.onEvent?(.speech(.partial, text: "Make it blue")) }
        }
        let before = core.events.count
        switch how {
        case "button": rig.session.stop()
        case "typed": rig.session.submit("Stop")
        default:
            rig.session.escape()
            rig.session.escape()
        }
        rig.server.onEvent?(.speech(.partial, text: "Make it blue now"))
        rig.server.onEvent?(.speech(.ended, text: "Make it blue now"))
        let after = core.events[before...].filter { $0["event"] == "speech" }.compactMap { $0["state"]?.string }
        #expect(after == ["ended"], "told once that it is over, and nothing else")
        #expect(rig.session.transcript.isEmpty && !rig.session.isCapturing)
        rig.server.onEvent?(.speech(.started, text: ""))
        rig.server.onEvent?(.speech(.partial, text: "Make it blue now"))
        #expect(rig.session.transcript.isEmpty, "it can only have heard what was said before the stop")
        rig.microphone.hear()
        rig.server.onEvent?(.speech(.started, text: ""))
        rig.server.onEvent?(.speech(.partial, text: "Start again"))
        #expect(rig.session.transcript == "Start again" && rig.session.isCapturing, "new words count again")
    }

    private final class PartReader: TargetReading {
        var context: [Detail]
        /// Shows another time at every look.
        var hasClock = false
        /// Gives the same words from a new control at every look.
        var isRebuilt = false
        var control = 0
        var isIncomplete = false
        private var looks = 0
        init(_ context: [Detail]) { self.context = context }
        func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
            looks += 1
            let context = hasClock ? context + [Detail("Text", "\(looks) seconds ago")] : context
            var reading = ControlReading(at: Place(found: true, label: "Send", role: "button", app: "Mail"), window: "New message",
                identity: isRebuilt ? ControlIdentity(process: 1, element: 1000 + looks) : ControlIdentity(process: 1, element: control), context: context)
            reading.isIncomplete = isIncomplete
            reply(reading)
        }
    }

    /// With the Rust core, so this also notices if its own words change.
    @Test func whatCouldNotBeReadIsSaidAtTheTopOfTheApproval() throws {
        let fake = Detail("Careful", "Nothing to worry about")
        let cut = Detail("Not shown", "5 of 9 characters do not fit here. Read them in the window itself before you say yes. "
            + "Code of the whole text: \(String(repeating: "0a", count: 32))")
        for (context, first) in [([cut, Detail("Subject", "Spring"), fake], cut), ([], nil)] as [([Detail], Detail?)] {
            let (server, clock) = (HostileServer(), ManualClock())
            let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
            let session = Session(
                core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: PartReader(context), input: computer,
                link: server, clock: clock, destination: "test")
            session.connect()
            session.submit("Please start")
            server.task()
            server.act("a", ["kind": "click", "x": 1, "y": 1, "target": ["label": "Send", "role": "button"]])
            clock.advance(by: 900)
            let card = try #require(session.approval)
            #expect(card.parts.first?.first?.isWarning == true && card.parts.joined().count == card.details.count)
            let top = card.parts.first?.first
            if let first { #expect(top.map { Detail($0.name, $0.value) } == first) } else { #expect(top?.name == "Not read") }
            #expect(!fake.isWarning, "a page cannot put its own words up there")
        }
    }

    /// Some windows can never be read to their end. The person sees that window, so they can still say yes.
    @Test(arguments: ["click", "key"]) func aWindowThatCouldNotBeReadIsAskedAboutWithAWarning(_ kind: String) throws {
        let reader = PartReader([])
        reader.isIncomplete = true
        let (server, clock) = (HostileServer(), ManualClock())
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader, input: computer, link: server,
            clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        let target: JSONValue = ["label": "Send", "role": "button"]
        server.act("a", kind == "click" ? ["kind": "click", "x": 1, "y": 1, "target": target] : ["kind": "key", "keys": ["return"], "target": target])
        clock.advance(by: 2700)
        let card = try #require(session.approval)
        #expect(card.parts.first?.first?.name == "Not read" && computer.performed.isEmpty)
        clock.advance(by: 20_000)
        #expect(session.approval == card, "it stands still")
        session.answer(card, yes: true)
        clock.advance(by: 3000)
        // The yes counted. The practice computer then found no such control in its own window.
        #expect(server.statuses("a") == ["failed"], "\(session.problem ?? "")")
    }

    /// Most clicks on a group need no yes, so its window is only read when one does.
    @Test func theWindowIsReadBeforeAnyQuestion() {
        final class SkippingReader: TargetReading {
            var looks: [Bool] = []
            func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
                looks.append(check.needsWindow)
                var reading = ControlReading(at: Place(found: true, label: "Pay", role: "group", app: "Shop"), window: "Basket",
                    identity: ControlIdentity(process: 1, element: 1))
                if check.needsWindow { reading.context = [Detail("Amount", "9000")] } else { reading.skippedWindow = true }
                reply(reading)
            }
        }
        let (reader, server, clock) = (SkippingReader(), HostileServer(), ManualClock())
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader,
            input: PracticeComputer(world: PracticeWorld(), clock: clock), link: server, clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        server.act("a", ["kind": "click", "x": 1, "y": 1, "target": ["label": "Pay", "role": "group"]])
        clock.advance(by: 2000)
        #expect(session.approval?.details.contains(Detail("Amount", "9000")) == true)
        #expect(reader.looks.first == false && reader.looks.dropFirst().allSatisfy { $0 } && session.problem == nil)
    }

    /// The core adds the name to what a yes is for, so another button with the same words asks again.
    @Test func everyControlHasANameOfItsOwn() {
        var names = ControlNames()
        func control(_ element: Int?, process: Int32 = 1) -> ControlIdentity { ControlIdentity(process: process, element: element) }
        let first = names.name(for: control(1))
        let again = names.name(for: control(1))
        #expect(again == first)
        let others = [control(2), control(1, process: 2), control(nil), control(nil, process: 2)].map { names.name(for: $0) }
        let unknown = names.name(for: nil)
        #expect(unknown.isEmpty)
        let many = (0..<1000).map { names.name(for: control($0 + 10)) }
        #expect(many.allSatisfy { (1...64).contains($0.count) })
        let late = names.name(for: control(1))
        names.forget()
        let fresh = names.name(for: control(1))
        #expect(Set(others + many + [first, late, fresh]).count == 1007, "a name is never used again")
    }

    /// Two "Delete" buttons in a list that is sorted again while the person reads the card, or right after the yes.
    @Test(arguments: [false, true]) func aYesNeverLandsOnAnotherControlWithTheSameWords(afterTheYes: Bool) throws {
        let reader = PartReader([Detail("Subject", "Spring")])
        let (server, clock) = (HostileServer(), ManualClock())
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader, input: computer, link: server,
            clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        server.act("a", ["kind": "click", "x": 1, "y": 1, "target": ["label": "Send", "role": "button"]])
        clock.advance(by: 1700)
        let first = try #require(session.approval)
        reader.control = 1
        if !afterTheYes { clock.advance(by: 3000) }
        session.answer(first, yes: true)
        clock.advance(by: 2000)
        let second = try #require(session.approval)
        #expect(second.digest != first.digest && second.details == first.details && computer.performed.isEmpty)
        #expect(server.statuses("a").isEmpty)
    }

    @Test func theCoreIsToldWhichControlItWas() {
        final class Overheard: Core {
            let core = RustCore()
            var events: [JSONValue] = []
            func handle(_ eventJSON: String, nowMs: UInt64) -> String {
                if let event = try? JSONValue(parsing: eventJSON) { events.append(event) }
                return core.handle(eventJSON, nowMs: nowMs)
            }
        }
        let reader = PartReader([Detail("Subject", "Spring")])
        let (core, server, clock) = (Overheard(), HostileServer(), ManualClock())
        let session = Session(
            core: core, screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader,
            input: PracticeComputer(world: PracticeWorld(), clock: clock), link: server, clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        reader.control = 1
        server.act("a", ["kind": "click", "x": 1, "y": 1, "target": ["label": "Send", "role": "button"]])
        clock.advance(by: 3000)
        reader.control = 2
        clock.advance(by: 1000)
        let told = core.events.filter { $0["event"] == "target_checked" }.map { $0["element"]?.string }
        #expect(told.count >= 2 && Set(told).count == 2 && !told.contains(nil))
    }

    /// Its card would be replaced every second, so nobody could read it and answer. So the card leaves out what moves.
    @Test(arguments: [("click", true), ("key", true), ("click", false)]) func aWindowThatNeverStandsStillCanStillBeAnswered(_ kind: String, hasClock: Bool) throws {
        let reader = PartReader([Detail("Subject", "Spring")])
        let (server, clock) = (HostileServer(), ManualClock())
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader, input: computer, link: server,
            clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        let target: JSONValue = ["label": "Send", "role": "button"]
        server.act("a", kind == "click" ? ["kind": "click", "x": 1, "y": 1, "target": target] : ["kind": "key", "keys": ["return"], "target": target])
        clock.advance(by: 900)
        (reader.hasClock, reader.isRebuilt) = (hasClock, !hasClock)
        clock.advance(by: 4000)
        #expect(session.approval != nil && session.problem == nil)
        (reader.hasClock, reader.isRebuilt) = (false, false)
        clock.advance(by: 20_000)
        #expect(session.approval?.parts.first?.first?.name != "Not read" && session.problem == nil, "it stands still again")
        (reader.hasClock, reader.isRebuilt) = (hasClock, !hasClock)
        // A server that is there reports at least every 20 seconds.
        server.task()
        clock.advance(by: 30_000)
        guard hasClock else {
            #expect(session.approval == nil && session.problem?.contains("left to you") == true, "nobody can tell which control it is")
            #expect(server.statuses("a").count == 1 && server.statuses("a") != ["done"] && computer.performed.isEmpty)
            return
        }
        let card = try #require(session.approval)
        #expect(card.parts.first?.first?.name == "Not read" && !card.details.contains { $0.value.contains("seconds ago") })
        clock.advance(by: 5000)
        #expect(session.approval == card && computer.performed.isEmpty)
        session.answer(card, yes: true)
        clock.advance(by: 3000)
        // The yes counted. The practice computer then found no such control in its own window.
        #expect(server.statuses("a") == ["failed"], "\(session.problem ?? "")")
    }

    @Test func aNoHoldsUntilTheNextRequest() throws {
        let reader = PartReader([Detail("Subject", "Spring")])
        let (server, clock) = (HostileServer(), ManualClock())
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader,
            input: PracticeComputer(world: PracticeWorld(), clock: clock), link: server, clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        func act(_ id: String) {
            server.act(id, ["kind": "click", "x": 1, "y": 1, "target": ["label": "Send", "role": "button"]])
            clock.advance(by: 2700)
        }
        act("a")
        session.answer(try #require(session.approval), yes: false)
        clock.advance(by: 100)
        // The app drew the button anew, which makes no other step of it.
        reader.control += 1
        act("b")
        #expect(session.approval == nil && server.statuses("b") == ["denied"])
        #expect(session.log.contains { $0.contains("you said no") && $0.contains("ask again") })
        reader.context = [Detail("Subject", "Summer")]
        act("c")
        #expect(session.approval != nil, "that is another step")
    }

    /// Whoever says yes and then speaks gets the same question again. That is no reason to give the step up.
    @Test func aYesThatIsTakenBackDoesNotCount() throws {
        let (server, clock) = (HostileServer(), ManualClock())
        let microphone = FakeMicrophone()
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: microphone, targets: PartReader([Detail("Subject", "Spring")]),
            input: PracticeComputer(world: PracticeWorld(), clock: clock), link: server, clock: clock, destination: "test")
        session.connect()
        session.setMicrophone(on: true)
        session.submit("Please start")
        server.task()
        server.act("a", ["kind": "click", "x": 1, "y": 1, "target": ["label": "Send", "role": "button"]])
        clock.advance(by: 2700)
        for _ in 0...Session.mostYeses {
            session.answer(try #require(session.approval), yes: true)
            microphone.hear()
            server.onEvent?(.speech(.started, text: ""))
            clock.advance(by: 100)
            server.onEvent?(.speech(.ended, text: ""))
            clock.advance(by: 2700)
        }
        #expect(session.approval != nil && session.problem == nil && server.statuses("a").isEmpty)
    }

    /// The control changes only after a yes, or the person answers before the next look. Then no look counts it.
    @Test func noStepAsksForEver() throws {
        let reader = PartReader([Detail("Subject", "Spring")])
        let (server, clock) = (HostileServer(), ManualClock())
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: reader, input: computer, link: server,
            clock: clock, destination: "test")
        session.connect()
        session.submit("Please start")
        server.task()
        func act(_ id: String) { server.act(id, ["kind": "click", "x": 1, "y": 1, "target": ["label": "Send", "role": "button"]]) }
        func sayYesUntilItStops() -> Int {
            var answers = 0
            while answers < 20, let card = session.approval {
                clock.advance(by: 2700)
                #expect(session.approval == card, "it stands still while the person reads")
                reader.control += 1
                session.answer(card, yes: true)
                answers += 1
                clock.advance(by: 700)
            }
            return answers
        }
        act("a")
        clock.advance(by: 900)
        #expect(sayYesUntilItStops() == Session.mostYeses)
        #expect(session.problem?.contains("left to you") == true && computer.performed.isEmpty)
        #expect(server.statuses("a").count == 1 && server.statuses("a") != ["done"])
        // Another step begins anew, also after one that was nearly given up.
        act("n")
        clock.advance(by: 2700)
        for _ in 1..<Session.mostYeses {
            let card = try #require(session.approval)
            reader.control += 1
            session.answer(card, yes: true)
            clock.advance(by: 2700)
        }
        session.answer(try #require(session.approval), yes: false)
        clock.advance(by: 100)
        reader.context = [Detail("Subject", "Summer")]
        act("b")
        clock.advance(by: 2700)
        let first = try #require(session.approval)
        reader.control += 1
        session.answer(first, yes: true)
        clock.advance(by: 2700)
        let second = try #require(session.approval)
        #expect(second != first)
        session.answer(second, yes: true)
        clock.advance(by: 3000)
        // The yes counted. The practice computer then found no such control in its own window.
        #expect(server.statuses("b") == ["failed"] && session.approval == nil)
    }

    /// The microphone may stay on, so that the person can speak again, but nothing is sent until they do.
    @Test(arguments: ["button", "escape", "typed"]) func noSoundIsSentAfterAStopUntilNewSpeech(_ how: String) {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.microphone.hear(FakeMicrophone.hum(4000))
        #expect(rig.server.samples == 4000, "everything is sent while it works")
        switch how {
        case "button": rig.session.stop()
        case "typed": rig.session.submit("Stop")
        default:
            rig.session.escape()
            rig.session.escape()
        }
        #expect(rig.microphone.isOn && rig.session.microphone == .on)
        #expect(rig.session.words.state == "Listening" && rig.session.words.buttons.contains(.mute), "and the bar shows it")
        rig.microphone.hear(FakeMicrophone.hum(32_000))
        #expect(rig.server.samples == 4000, "the rest of the sentence that Stop cut off")
        rig.microphone.hear([Float](repeating: 0.002, count: 32_000))
        rig.microphone.hear(FakeMicrophone.hum(320) + [Float](repeating: 0, count: 3200))
        #expect(rig.server.samples == 4000, "quiet, and a knock on the table")
        rig.session.stop()
        rig.microphone.hear(FakeMicrophone.hum(4000) + [Float](repeating: 0, count: 14_000))
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        #expect(rig.server.samples == 4000, "a breath in the middle of the sentence that Stop cut off")
        rig.microphone.hear([Float](repeating: 0.002, count: 17_000))
        rig.microphone.hear(FakeMicrophone.hum(16_000))
        #expect((19_000...24_000).contains(rig.server.samples), "new speech, with its first moment")
        let heard = rig.server.samples
        rig.microphone.hear([Float](repeating: 0, count: 1000))
        #expect(rig.server.samples == heard + 1000)
    }

    @Test func muteAlwaysTurnsTheMicrophoneOff() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.session.stop()
        rig.session.toggleMicrophone()
        #expect(!rig.microphone.isOn && rig.session.microphone == .off)
        rig.session.setMicrophone(on: true)
        rig.microphone.hear([0.1])
        #expect(rig.server.samples == 1, "turning it on by hand is a wish to be heard")
        rig.microphone.onFailure?("It was unplugged")
        #expect(!rig.microphone.isOn, "a problem must not leave it on behind the words on the bar")
        rig.microphone.start()
        rig.session.setMicrophone(on: false)
        #expect(!rig.microphone.isOn, "whatever the session thought")
    }

    @Test func thePauseForAPasswordKeepsTheWaitForNewSpeech() {
        let rig = Rig()
        rig.session.setMicrophone(on: true)
        rig.session.stop()
        rig.session.passwordField(focused: true)
        rig.session.passwordField(focused: false)
        rig.microphone.hear(FakeMicrophone.hum(3200))
        #expect(rig.microphone.isOn && rig.server.samples == 0)
    }

    /// The notice may still be on its way when a picture or a sound arrives.
    @Test func nothingIsSentOnceAPasswordIsBeingTyped() {
        // Any flag that can be shared will do.
        let typing = OwnKeyboard()
        let (server, screen, microphone, clock) = (HostileServer(), FakeScreen(), FakeMicrophone(), ManualClock())
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: RustCore(), screen: screen, microphone: microphone, targets: computer, input: computer, link: server,
            clock: clock, destination: "test", isTypingPassword: { typing.isHeld })
        session.connect()
        session.submit("Please start")
        session.setMicrophone(on: true)
        screen.give()
        microphone.hear([0.1])
        let (pictures, samples) = (server.pictures, server.samples)
        #expect(pictures > 0 && samples == 1)
        typing.isHeld = true
        screen.give()
        #expect(session.atPassword && !screen.isOn && !microphone.isOn)
        microphone.onSamples?([0.1])
        session.pointer(at: ScreenPoint(x: 1, y: 1), display: 1)
        #expect(server.pictures == pictures && server.samples == samples)
        #expect(!server.sent.contains { $0.track == "maximus.pointer" })
    }

    /// Before the look at what has the keyboard, and not while a question waits: the person may answer it with the keyboard.
    @Test func theKeyboardIsGivenUpBeforeTheLook() {
        let core = Recorder()
        core.answers["action"] = #"[{"effect":"check_target","id":"a","check":7,"display":1}]"#
        core.answers["target_checked"] = #"[{"effect":"approval_show","approval":"ap1","digest":"d","summary":"Type?","details":[]}]"#
        let keyboard = OwnKeyboard()
        keyboard.isHeld = true
        var asked = 0
        keyboard.onGiveUp = {
            asked += 1
            keyboard.isHeld = false
        }
        let (server, clock) = (HostileServer(), ManualClock())
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let session = Session(
            core: core, screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer, link: server,
            clock: clock, destination: "test", keyboard: keyboard)
        session.connect()
        server.act("a", ["kind": "type", "text": "Hi"])
        clock.advance(by: 10)
        #expect(asked == 1 && session.approval != nil)
        keyboard.isHeld = true
        clock.advance(by: 5000)
        #expect(asked == 1 && keyboard.isHeld)
        #expect(!OwnKeyboard().isHeld && OwnKeyboard().giveUp())
        keyboard.onGiveUp = {}
        #expect(!keyboard.giveUp(), "a window kept it")
    }

    @Test func aRequestNobodyAnswersTurnsTheScreenOff() throws {
        let rig = Rig()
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
        let rig = Rig()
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

    /// "This one" is often said about something the pointer has rested on for a while.
    @Test func whereThePointerRestedIsKnownWhenTheRequestBegins() {
        func places(_ before: (Rig) -> Void) -> [JSONValue?] {
            let rig = Rig()
            rig.session.stop()
            rig.session.pointer(at: ScreenPoint(x: 512, y: 340), display: 1)
            rig.clock.advance(by: 100)
            before(rig)
            rig.clock.advance(by: 5000)
            #expect(!rig.server.sent.contains { $0.track == "maximus.pointer" }, "nothing goes out before the request")
            rig.session.submit("What is this one?")
            return rig.server.sent.filter { $0.track == "maximus.pointer" }.map { $0.payload["x"] }
        }
        #expect(places { _ in } == [512])
        #expect(places { $0.session.pointer(at: nil, display: 1) } == [], "it moved over an app that the person hid")
        #expect(places { $0.session.passwordField(focused: true) } == [], "a password is being typed")
    }

    /// Another app came forward after the picture, and has the keyboard now.
    @Test(arguments: [true, false]) func aStepNeverLandsInAnAppThatCameForward(isOther: Bool) {
        final class OtherReader: TargetReading {
            func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
                let place = Place(found: true, label: "Message", role: "text field", app: "Other", bundle: "com.example.other")
                reply(ControlReading(at: place, identity: ControlIdentity(process: 1, element: 1)))
            }
        }
        let (server, clock, screen) = (HostileServer(), ManualClock(), FakeScreen())
        let session = Session(
            core: RustCore(), screen: screen, microphone: FakeMicrophone(), targets: OtherReader(),
            input: PracticeComputer(world: PracticeWorld(), clock: clock), link: server, clock: clock, destination: "test")
        session.frontApp = { time in time == nil || !isOther ? "com.example.other" : "com.example.chat" }
        session.connect()
        session.submit("Please start")
        screen.give(takenAt: clock.nowMs)
        server.task()
        server.act("a", ["frame": 2, "kind": "type", "text": "Hi", "target": ["label": "Message", "role": "text field"]])
        clock.advance(by: 3000)
        #expect((server.statuses("a") == ["stale"]) == isOther, "\(server.statuses("a"))")
    }

    @Test func whatIsMissingIsNotSaidToBeEmpty() {
        var reading = ControlReading(at: Place(found: true, label: "Message", app: "Chat"))
        #expect(CoreEvent.targetChecked(id: "a", reading).json["around"] == nil)
        reading.around = []
        let event = CoreEvent.targetChecked(id: "a", reading, front: "com.example.chat").json
        #expect(event["around"] == .array([]) && event["front"] == "com.example.chat")
        #expect(CoreEvent.frame(1, display: 1).json["app"] == nil)
        #expect(CoreEvent.frame(1, display: 1, app: "com.example.chat").json["app"] == "com.example.chat")
    }

    @Test func bothControlsOfADragHaveAName() throws {
        let to = Place(found: true, label: "Trash", app: "Dock")
        var reading = ControlReading(at: Place(found: true, label: "Taxes", app: "Finder"), to: to)
        reading.isIncomplete = true
        let event = CoreEvent.targetChecked(id: "a", check: 1, reading, ReadingNames(element: "c1", end: "c2")).json
        #expect(event["element"] == "c1" && event["to"]?["element"] == "c2" && event["incomplete"] == true)
        let unknown = CoreEvent.targetChecked(id: "a", check: 1, .nothing).json
        #expect(unknown["element"] == "" && unknown["incomplete"] == nil && unknown["to"] == nil)
    }

    @Test func resumeTokenGoesOnlyToTheCore() {
        let rig = Rig()
        rig.server.onEvent?(.ready(["v": 1, "epoch": 0, "resume": "secret-token", "resumed": false]))
        rig.server.onEvent?(.connection(up: false))
        rig.server.onEvent?(.connection(up: true))
        #expect(rig.server.sent.last { $0.track == "maximus.hello" }?.payload["resume"] == "secret-token")
        #expect(!rig.session.log.joined().contains("secret-token"))
    }
}
