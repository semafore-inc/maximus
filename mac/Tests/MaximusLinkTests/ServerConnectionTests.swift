import CoreGraphics
import Foundation
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusLink

@MainActor final class FakeWire: Wire {
    var onEvent: ((WireEvent) -> Void)?
    var opened = false, closed = false
    var messages: [(track: String, message: JSONValue)] = []
    var pictures: [(name: String, at: UInt64)] = []
    var samples: [Float] = []
    /// In order: what was handed over.
    var order: [String] = []
    /// When true, nothing that is handed over leaves.
    var isStuck = false { didSet { if !isStuck { (hasPicture, hasSound) = (false, false) } } }
    var hasPicture = false, hasSound = false
    var error: WireError?

    func open() { opened = true }
    func close() { closed = true }
    func send(track: String, _ message: JSONValue) throws(WireError) {
        if let error { throw error }
        messages.append((track, message))
        order.append(track)
    }
    func send(picture: Data, takenAt ms: UInt64) throws(WireError) {
        #expect(!hasPicture, "only one at a time, or it could not be taken back")
        pictures.append((String(decoding: picture, as: UTF8.self), ms))
        order.append("picture")
        hasPicture = isStuck
    }
    func send(sound: [Float]) throws(WireError) {
        #expect(!hasSound && sound.count <= 1600)
        samples += sound
        order.append("sound")
        hasSound = isStuck
    }
    func accept(perSecond: Int = 1) { onEvent?(.opened(WireLimits(picturesPerSecond: perSecond, pictureBytes: 100_000))) }
}

/// Names a picture by its width. It answers when the test says so, or at once.
@MainActor final class FakeEncoder: PictureEncoding {
    var isSlow = false, fails = false
    var waiting: [() -> Void] = []
    var count = 0
    func encode(_ image: CGImage, maxBytes: Int, reply: @escaping @MainActor (Data?) -> Void) {
        count += 1
        let result = fails ? nil : Data("\(image.width)".utf8)
        if isSlow { waiting.append { reply(result) } } else { reply(result) }
    }
    func finish() {
        let all = waiting
        waiting = []
        all.forEach { $0() }
    }
}

@MainActor final class Line {
    let clock = ManualClock()
    let encoder = FakeEncoder()
    var wires: [FakeWire] = []
    var events: [ServerEvent] = []
    private(set) var link: ServerConnection!
    var wire: FakeWire { wires.last! }
    var states: [LinkState] { events.compactMap { if case .link(let state) = $0 { state } else { nil } } }
    var ups: [Bool] { events.compactMap { if case .connection(let up) = $0 { up } else { nil } } }

    init(open: Bool = true, perSecond: Int = 1) {
        link = ServerConnection(encoder: encoder, clock: clock, spread: { 1 }) { [unowned self] in
            wires.append(FakeWire())
            return wires.last!
        }
        link.onEvent = { [unowned self] in events.append($0) }
        guard open else { return }
        clock.advance(by: 10_000)
        link.connect()
        wire.accept(perSecond: perSecond)
    }

    /// The number is also the picture's width, so that a test can tell them apart.
    func show(_ number: Int, display: Int = 1) {
        link.send(CapturedFrame(number: number, display: display, image: FakeScreen.picture(shade: 0.5, size: number)!, changed: [], isFull: true))
    }
    var shown: [String] { wire.pictures.map(\.name) }
}

/// The rules of the contract and of privacy, without any network.
@MainActor struct ServerConnectionTests {
    // MARK: Connecting

    @Test func theCoreHearsThatThereIsNoConnectionFirst() {
        let line = Line(open: false)
        line.link.connect()
        #expect(line.events == [.link(.connecting), .connection(up: false)])
        #expect(line.wire.opened)
        line.wire.accept()
        #expect(line.events.suffix(2) == [.link(.connected), .connection(up: true)])
        line.link.connect()
        #expect(line.wires.count == 1, "it is connected already")
    }

    @Test func itTriesAgainAndWaitsLongerEachTime() {
        let line = Line(open: false)
        line.link.connect()
        var waits: [UInt64] = []
        for count in 1...8 {
            line.wire.onEvent?(.lost("No answer"))
            #expect(line.states.last == .tryingAgain("No answer"))
            let start = line.clock.nowMs
            while line.wires.count == count { line.clock.advance(by: 100) }
            waits.append(line.clock.nowMs - start)
        }
        #expect(waits == [500, 1000, 2000, 4000, 8000, 15_000, 15_000, 15_000])
        #expect(line.ups == [false], "it was never up")
    }

    @Test func aConnectionThatLastedStartsTheWaitsAfresh() {
        let line = Line()
        for _ in 0..<3 {
            line.wire.onEvent?(.lost("Gone"))
            line.clock.advance(by: 15_000)
        }
        line.wire.accept()
        line.clock.advance(by: 30_000)
        line.wire.onEvent?(.lost("Gone"))
        let count = line.wires.count
        line.clock.advance(by: 500)
        #expect(line.wires.count == count + 1)
        #expect(line.ups == [false, true, false, true, false])
    }

    /// A server that takes every connection and drops it at once must not be asked all the time.
    @Test func aConnectionThatEndsAtOnceCountsAsAFailure() {
        let line = Line()
        for _ in 0..<5 {
            line.wire.onEvent?(.lost("Gone"))
            line.clock.advance(by: 20_000)
            line.wire.accept()
        }
        line.wire.onEvent?(.lost("Gone"))
        let count = line.wires.count
        line.clock.advance(by: 10_000)
        #expect(line.wires.count == count)
    }

    @Test func aRefusalWaitsForThePerson() {
        let line = Line(open: false)
        line.link.connect()
        line.wire.onEvent?(.refused("The server did not accept the token."))
        line.clock.advance(by: 600_000)
        #expect(line.wires.count == 1)
        #expect(line.states.last == .refused("The server did not accept the token."))
        line.link.connect()
        #expect(line.wires.count == 2)
    }

    @Test func retryDoesNotWait() {
        let line = Line(open: false)
        line.link.connect()
        for _ in 0..<5 { line.wire.onEvent?(.lost("Gone")); line.clock.advance(by: 15_000) }
        line.wire.onEvent?(.lost("Gone"))
        let count = line.wires.count
        line.link.connect()
        #expect(line.wires.count == count + 1)
        line.wire.accept()
        line.clock.advance(by: 60_000)
        #expect(line.wires.count == count + 1, "the earlier wait is over")
    }

    @Test func disconnectingIsForGood() {
        let line = Line()
        line.show(1)
        let old = line.wire
        let before = line.events.count
        line.link.disconnect()
        line.link.disconnect()
        #expect(old.closed)
        old.onEvent?(.message(topic: "maximus.task", ["v": 1]))
        old.onEvent?(.lost("Gone"))
        line.show(2)
        line.link.send(track: "maximus.typed", payload: ["text": "x"])
        line.clock.advance(by: 100_000)
        #expect(line.events.count == before && line.wires.count == 1 && old.messages.isEmpty)
    }

    @Test func nothingFromAnOldConnectionCounts() {
        let line = Line()
        let old = line.wire, listener = old.onEvent
        old.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        line.wire.accept()
        let before = line.events.count
        listener?(.message(topic: "maximus.action", ["v": 1, "frame": 1]))
        listener?(.lost("Gone"))
        #expect(line.events.count == before && !line.wire.closed)
        #expect(old.onEvent == nil)
    }

    @Test func nothingIsSentAgainAfterAReconnection() {
        let line = Line()
        line.show(1)
        line.show(2)
        line.wire.isStuck = true
        line.link.send(samples: FakeMicrophone.hum(4000))
        line.wire.onEvent?(.lost("Gone"))
        // While there is no connection.
        line.show(3)
        line.link.send(samples: FakeMicrophone.hum(4000))
        line.link.send(track: "maximus.pointer", payload: ["at": 1])
        line.clock.advance(by: 500)
        line.wire.accept()
        line.clock.advance(by: 10_000)
        #expect(line.wire.order.isEmpty)
        line.link.send(samples: [0.5])
        line.clock.advance(by: 1000)
        #expect(line.wire.order == ["sound"] && line.wire.samples == [0.5], "something new brings nothing old along")
    }

    // MARK: Messages

    @Test func messagesPassBothWays() {
        let line = Line()
        line.link.send(track: "maximus.hello", payload: ["v": 1, "epoch": 1])
        #expect(line.wire.messages.map(\.track) == ["maximus.hello"])
        line.wire.onEvent?(.message(topic: "maximus.ready", ["v": 1, "resume": "r"]))
        line.wire.onEvent?(.message(topic: "maximus.task", ["v": 1, "task": "t"]))
        line.wire.onEvent?(.message(topic: "maximus.say", ["v": 1, "text": "Hello"]))
        line.wire.onEvent?(.message(topic: "maximus.later", ["v": 1]))
        line.wire.onEvent?(.speech(.started, text: ""))
        #expect(
            line.events.suffix(4) == [
                .ready(["v": 1, "resume": "r"]), .task(["v": 1, "task": "t"]), .say(["v": 1, "text": "Hello"]),
                .speech(.started, text: ""),
            ])
    }

    @Test func aMessageThatIsTooLongIsNotLostWithoutAWord() {
        let line = Line()
        line.wire.error = .tooLarge
        line.link.send(track: "maximus.typed", payload: ["text": "very long"])
        guard case .problem = line.events.last else { return #expect(Bool(false), "nothing was said") }
        #expect(!line.wire.closed)
    }

    @Test func aFullQueueEndsTheConnection() {
        let line = Line()
        line.wire.error = .full
        line.link.send(track: "maximus.result", payload: ["id": "a"])
        #expect(line.wires[0].closed && line.ups.last == false)
        line.clock.advance(by: 500)
        #expect(line.wires.count == 2)
    }

    // MARK: Pictures

    @Test func onlyTheNewestPictureWaits() {
        let line = Line(perSecond: 4)
        line.show(1)
        for number in 2...6 {
            line.clock.advance(by: 20)
            line.show(number)
        }
        #expect(line.shown == ["1"])
        line.clock.advance(by: 1000)
        #expect(line.shown == ["1", "6"])
        #expect(line.wire.pictures[1].at == 10_100, "the time when it was taken, not when it was sent")
        #expect(line.encoder.count == 2, "a picture that is not sent is not encoded")
    }

    @Test func picturesKeepToTheRate() {
        let line = Line(perSecond: 4)
        var times: [UInt64] = []
        for number in 1...300 {
            line.clock.advance(by: 10)
            line.show(number)
            if line.wire.pictures.count > times.count { times.append(line.clock.nowMs) }
        }
        #expect((11...13).contains(times.count))
        #expect(zip(times, times.dropFirst()).allSatisfy { $1 - $0 >= 250 })
    }

    /// The client library would send both, and could take neither back.
    @Test func aSecondPictureWaitsUntilTheFirstHasLeft() {
        let line = Line()
        line.wire.isStuck = true
        line.show(1)
        line.clock.advance(by: 3000)
        line.show(2)
        line.clock.advance(by: 3000)
        #expect(line.shown == ["1"])
        line.wire.isStuck = false
        line.clock.advance(by: 10)
        #expect(line.shown == ["1", "2"])
    }

    @Test func pictureNumbersMeanTheSameToBothSides() throws {
        let line = Line(perSecond: 4)
        for number in [5, 6, 7] { line.show(number) }
        line.clock.advance(by: 1000)
        // 5 became the first one for the server, and 7 the second.
        #expect(line.shown == ["5", "7"])
        line.wire.onEvent?(.message(topic: "maximus.action", ["id": "a", "frame": 2]))
        line.wire.onEvent?(.message(topic: "maximus.action", ["id": "b", "frame": 9]))
        line.wire.onEvent?(.message(topic: "maximus.action", ["id": "c"]))
        #expect(line.events.suffix(3) == [.action(["id": "a", "frame": 7]), .action(["id": "b", "frame": 0]), .action(["id": "c"])])
        for (frame, wanted) in [(4, 0), (5, 1), (6, 1), (7, 2), (12, 2)] {
            line.link.send(track: "maximus.result", payload: ["id": "a", "frame": .number(Double(frame))])
            #expect(line.wire.messages.last?.message["frame"]?.int == wanted)
        }
        line.link.send(track: "maximus.result", payload: ["id": "a"])
        #expect(line.wire.messages.last?.message["frame"] == nil)
    }

    @Test func numbersStartAgainWithAConnection() {
        let line = Line()
        line.show(5)
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        line.wire.accept()
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 1]))
        #expect(line.events.last == .action(["frame": 0]), "it has seen nothing yet")
        line.show(6)
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 1]))
        #expect(line.events.last == .action(["frame": 6]))
    }

    @Test func anotherDisplayIsNamedRightBeforeItsPicture() {
        let line = Line()
        line.show(1)
        for number in 2...3 {
            line.link.send(track: "maximus.screen", payload: ["v": 1, "epoch": 3, "frame": .number(Double(number)), "display": 2])
            line.show(number, display: 2)
        }
        #expect(line.wire.order == ["picture"])
        line.clock.advance(by: 2000)
        #expect(line.wire.order == ["picture", "maximus.screen", "picture"])
        #expect(line.wire.messages[0].message == ["v": 1, "epoch": 3, "frame": 2, "display": 2])
    }

    /// The server takes a picture after a result as proof of what the step did. One from before is none.
    @Test func aPictureFromBeforeAResultIsNoProof() {
        let line = Line(perSecond: 4)
        line.show(1)
        line.show(2)
        line.clock.advance(by: 245)
        line.link.send(track: "maximus.result", payload: ["id": "a", "status": "done", "frame": 2])
        #expect(line.wire.messages[0].message["frame"] == 1)
        line.clock.advance(by: 20)
        #expect(line.shown == ["1"], "2 was taken before the step ended")
        line.show(3)
        #expect(line.shown == ["1", "3"])
    }

    /// The system gives a new picture only when something changes. So if none comes, the old one shows the screen as it is.
    @Test func aScreenThatStaysTheSameIsShownAllTheSame() {
        let line = Line(perSecond: 4)
        line.show(1)
        line.encoder.isSlow = true
        line.clock.advance(by: 500)
        line.show(2)
        line.link.send(track: "maximus.result", payload: ["id": "a", "status": "done", "frame": 2])
        line.encoder.isSlow = false
        line.encoder.finish()
        #expect(line.shown == ["1"], "it was being encoded when the step ended")
        line.clock.advance(by: 149)
        #expect(line.shown == ["1"])
        line.clock.advance(by: 1)
        #expect(line.shown == ["1", "2"])
    }

    @Test func aPictureThatDoesNotFitIsNotSent() {
        let line = Line()
        line.encoder.fails = true
        line.show(1)
        #expect(line.shown.isEmpty)
        guard case .problem = line.events.last else { return #expect(Bool(false), "nothing was said") }
    }

    // MARK: Sound

    @Test func soundGoesInOrderAndInShortPieces() {
        let line = Line()
        let sound = (0..<5000).map { Float($0) / 5000 }
        line.link.send(samples: Array(sound[..<700]))
        line.link.send(samples: Array(sound[700...]))
        line.clock.advance(by: 100)
        #expect(line.wire.samples == sound)
    }

    /// A hole in a sentence could turn "do not delete it" into "delete it", so the server has to notice.
    @Test func soundIsNeverLeftOutWithoutTheServerKnowing() {
        let line = Line()
        line.wire.isStuck = true
        for _ in 0..<30 { line.link.send(samples: FakeMicrophone.hum(1600)) }
        #expect(line.wires[0].closed && line.ups.last == false)
    }

    // MARK: Dropping

    @Test(arguments: [Dropping.password, .stopped, .appHidden, .requestOver])
    func aWaitingPictureIsDropped(why: Dropping) {
        let line = Line()
        line.show(1)
        line.show(2)
        line.link.drop(why)
        line.clock.advance(by: 60_000)
        #expect(line.shown == ["1"])
        #expect(line.wires.count == 1, "1 had left, so the connection stays")
        line.show(3)
        #expect(line.shown == ["1", "3"])
    }

    @Test(arguments: [Dropping.password, .stopped, .appHidden, .requestOver])
    func aPictureThatIsBeingEncodedIsDropped(why: Dropping) {
        let line = Line()
        line.encoder.isSlow = true
        line.show(1)
        line.link.drop(why)
        line.encoder.finish()
        line.clock.advance(by: 60_000)
        #expect(line.shown.isEmpty)
    }

    /// The client cannot give a picture back, so its connection ends.
    @Test(arguments: [Dropping.password, .stopped, .appHidden])
    func aPictureInsideTheClientIsDroppedWithItsConnection(why: Dropping) {
        let line = Line()
        line.wire.isStuck = true
        line.show(1)
        line.link.drop(why)
        #expect(line.wires[0].closed)
        #expect(line.wires.count == 2 && line.wire.opened, "a new one is made at once")
        #expect(line.ups == [false, true, false])
        line.wire.accept()
        line.clock.advance(by: 10_000)
        #expect(line.shown.isEmpty)
    }

    @Test func atTheEndOfARequestAPictureMayFinishLeaving() {
        let line = Line()
        line.wire.isStuck = true
        line.show(1)
        line.link.drop(.requestOver)
        line.clock.advance(by: 100)
        line.wire.isStuck = false
        line.clock.advance(by: 1000)
        #expect(!line.wire.closed)
        line.wire.isStuck = true
        line.show(2)
        line.link.drop(.requestOver)
        line.clock.advance(by: 249)
        #expect(!line.wires[0].closed)
        line.clock.advance(by: 1)
        #expect(line.wires[0].closed, "it is stuck, so it must not go out later")
    }

    @Test(arguments: [Dropping.password, .stopped])
    func unsentSoundIsDropped(why: Dropping) {
        let line = Line()
        line.wire.isStuck = true
        line.link.send(samples: FakeMicrophone.hum(3200))
        line.link.drop(why)
        #expect(line.wires[0].closed, "the server has to notice that a piece is missing")
        line.wire.accept()
        line.clock.advance(by: 1000)
        #expect(line.wire.samples.isEmpty)
    }

    @Test(arguments: [Dropping.requestOver, .appHidden])
    func soundGoesOnWhenOnlyTheLookingEnds(why: Dropping) {
        let line = Line()
        line.wire.isStuck = true
        line.link.send(samples: FakeMicrophone.hum(3200))
        line.link.drop(why)
        line.wire.isStuck = false
        line.clock.advance(by: 1000)
        #expect(line.wires.count == 1 && line.wire.samples.count == 3200)
    }

    @Test func droppingWithNothingUnsentKeepsTheConnection() {
        let line = Line()
        line.link.send(samples: FakeMicrophone.hum(3200))
        line.clock.advance(by: 100)
        line.show(1)
        line.link.drop(.stopped)
        line.link.drop(.password)
        #expect(line.wires.count == 1 && !line.wire.closed)
    }
}
