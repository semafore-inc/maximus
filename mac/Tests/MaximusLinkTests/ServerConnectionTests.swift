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
    /// When true, nothing that is handed over leaves: the first piece is on its way and stays there.
    var isStuck = false { didSet { if !isStuck { (hasPicture, hasSound) = (false, false) } } }
    /// When true, what is handed over waits inside the client and can be taken back.
    var isHeld = false { didSet { if !isHeld { (hasPicture, hasSound) = (false, false) } } }
    /// A piece of sound is being written, and none waits behind it.
    var isWritingSound = false
    private var piece = 0
    private(set) var startedAfter = 0
    /// A picture gets its number when it leaves.
    var lastPicture: Int { startedAfter + pictures.count - (isHeld && hasPicture ? 1 : 0) }
    var hasPicture = false, hasSound = false
    var error: WireError?

    func open(picturesAfter last: Int) { (opened, startedAfter) = (true, last) }
    /// The client begins to write what waits at the very moment of the end.
    var leavesAtTheEnd = false
    func close() {
        closed = true
        if leavesAtTheEnd { isHeld = false }
    }
    func send(track: String, _ message: JSONValue) throws(WireError) {
        if let error { throw error }
        messages.append((track, message))
        order.append(track)
    }
    /// What the client library would say. It is only looked at before a picture.
    var needsWhole = false
    /// It only turns out when the areas are handed over that they are of no use.
    var refusesAreas = false
    func send(picture: WirePicture, takenAt ms: UInt64) throws(WireError) -> Bool {
        #expect(!hasPicture, "only one at a time, or it could not be taken back")
        let name =
            switch picture {
            case .still(let data): String(decoding: data, as: UTF8.self)
            case .whole(let data, _): "full " + String(decoding: data, as: UTF8.self)
            case .areas(let areas): "+" + areas.map { String(decoding: $0.data, as: UTF8.self) }.joined(separator: "+")
            }
        if name.hasPrefix("+") {
            #expect(!needsWhole)
            guard !refusesAreas else { return false }
        }
        (needsWhole, refusesAreas) = (false, false)
        pictures.append((name, ms))
        order.append("picture")
        hasPicture = isStuck || isHeld
        return true
    }
    /// The server cannot use the areas it has, so the client drops those that wait, and says so.
    func refresh(tells: Bool = true) {
        if isHeld, hasPicture, pictures.last?.name.hasPrefix("+") == true { _ = takeBackPicture() }
        needsWhole = true
        if tells { onEvent?(.needsWhole) }
    }
    func send(sound: [Float]) throws(WireError) {
        #expect(!hasSound && sound.count <= 1600)
        samples += sound
        order.append("sound")
        hasSound = isStuck || isHeld
        piece = sound.count
    }
    func takeBackPicture() -> Bool {
        guard isHeld, hasPicture else { return hasPicture }
        pictures.removeLast()
        order.remove(at: order.lastIndex(of: "picture")!)
        hasPicture = false
        return false
    }
    func takeBackSound() -> Bool {
        guard isHeld, hasSound else { return hasSound || isWritingSound }
        samples.removeLast(piece)
        order.remove(at: order.lastIndex(of: "sound")!)
        hasSound = false
        return false
    }
    func accept(perSecond: Int = 1, takesAreas: Bool = false) {
        onEvent?(.opened(WireLimits(picturesPerSecond: perSecond, pictureBytes: 100_000, takesAreas: takesAreas)))
    }
}

/// Names a picture by its width. It answers when the test says so, or at once.
@MainActor final class FakeEncoder: PictureEncoding {
    var isSlow = false, fails = false
    var waiting: [() -> Void] = []
    var count: Int { orders.count }
    private(set) var orders: [PictureOrder] = []
    /// So many of the next areas hold only the part that matters first.
    var partial = 0
    /// What the next pictures are made of, for a server that takes no areas.
    var stills: [Data] = []
    func encode(_ image: CGImage, _ order: PictureOrder, reply: @escaping @MainActor (EncodedPicture?) -> Void) {
        orders.append(order)
        var result = fails ? nil : Self.make(image, order)
        if result != nil, !order.isFollowed, !stills.isEmpty { result = EncodedPicture(.still(stills.removeFirst())) }
        if let made = result, case .areas = made.content, partial > 0 {
            partial -= 1
            result = EncodedPicture(made.content, basis: made.basis, isPartial: true)
        }
        if isSlow { waiting.append { reply(result) } } else { reply(result) }
    }
    private static func make(_ image: CGImage, _ order: PictureOrder) -> EncodedPicture {
        let name = Data("\(image.width)".utf8)
        guard order.isFollowed, let pixels = Pixels(image, within: nil) else { return EncodedPicture(.still(name)) }
        let basis = PictureBasis(pixels: pixels, wholeBytes: 0)
        guard order.basis != nil else {
            return EncodedPicture(.whole(name, PictureSize(width: image.width, height: image.height)), basis: basis)
        }
        return EncodedPicture(.areas([PictureArea(x: 0, y: 0, width: 1, height: 1, data: name)]), basis: basis)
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

    init(open: Bool = true, perSecond: Int = 1, takesAreas: Bool = false, hasLimit: Bool = false) {
        link = ServerConnection(encoder: encoder, clock: clock, hasLimit: hasLimit, spread: { 1 }) { [unowned self] in
            wires.append(FakeWire())
            return wires.last!
        }
        link.onEvent = { [unowned self] in events.append($0) }
        guard open else { return }
        clock.advance(by: 10_000)
        link.connect()
        wire.accept(perSecond: perSecond, takesAreas: takesAreas)
    }

    /// The number is also the picture's width, so that a test can tell them apart.
    func show(_ number: Int, display: Int = 1, takenAt ms: UInt64? = nil, isLate: Bool = false, isFull: Bool = true) {
        var frame = CapturedFrame(
            number: number, display: display, image: FakeScreen.picture(shade: 0.5, size: number)!, changed: [], isFull: isFull, takenAt: ms)
        frame.isLate = isLate
        link.send(frame)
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

    // MARK: A server that is starting

    @Test func aStartingServerIsAskedAsOftenAsItSays() {
        let line = Line(open: false)
        line.link.connect()
        for minutes in [12, 11, 10] {
            line.wire.onEvent?(.waiting(.starting(minutes: minutes), askAgain: 10))
            #expect(line.states.last == .waiting(.starting(minutes: minutes)))
            let count = line.wires.count
            line.clock.advance(by: 9_999)
            #expect(line.wires.count == count)
            line.clock.advance(by: 1)
            #expect(line.wires.count == count + 1)
        }
        // Not even a short trouble in between has a longer wait because of it.
        line.wire.onEvent?(.lost("Gone"))
        let count = line.wires.count
        line.clock.advance(by: 500)
        #expect(line.wires.count == count + 1)
        line.wire.accept()
        #expect(line.states.last == .connected && line.ups == [false, true])
    }

    /// The platform holds a caller while the server starts. The attempt goes on, and the person knows why nothing happens.
    @Test func aCallThatIsHeldSaysThatMaximusIsStarting() {
        let line = Line(open: false)
        line.link.connect()
        line.wire.onEvent?(.starting)
        #expect(line.states.last == .waiting(.held(isLong: false)) && line.wires.count == 1 && !line.wire.closed)
        line.clock.advance(by: 95_000)
        line.wire.accept()
        #expect(line.states.last == .connected && line.wires.count == 1)
        line.clock.advance(by: 600_000)
        #expect(line.states.last == .connected, "the end of the patience means nothing any more")
    }

    /// The bar said "up to 2 minutes".
    @Test func afterTwoMinutesTheBarPromisesNothingAnyMore() {
        let line = Line(open: false)
        line.link.connect()
        line.wire.onEvent?(.starting)
        line.clock.advance(by: 119_999)
        #expect(line.states.last == .waiting(.held(isLong: false)))
        line.clock.advance(by: 1)
        #expect(line.states.last == .waiting(.held(isLong: true)) && line.wires.count == 1 && !line.wire.closed)
        line.wire.accept()
        #expect(line.states.last == .connected)
    }

    /// Nobody answered one call for long. That says nothing about a call that is made anew later.
    @Test(arguments: ["the person stopped", "it was lost", "it was refused"]) func aNewCallMayTakeTwoMinutesAgain(after end: String) {
        let line = Line(open: false)
        line.link.connect()
        line.wire.onEvent?(.starting)
        line.clock.advance(by: ServerWait.longestHoldMs)
        line.wire.onEvent?(.waiting(.held(isLong: true), askAgain: 1))
        #expect(line.states.last == .waiting(.held(isLong: true)))
        switch end {
        case "the person stopped":
            line.link.rest()
            line.link.connect()
        case "it was lost":
            line.clock.advance(by: 1000)
            line.wire.onEvent?(.lost("The connection was lost"))
            line.clock.advance(by: 500)
        default:
            line.clock.advance(by: 1000)
            line.wire.onEvent?(.refused("The key was not accepted."))
            line.link.connect()
        }
        line.clock.advance(by: 4000)
        line.wire.onEvent?(.starting)
        #expect(line.states.last == .waiting(.held(isLong: false)) && !line.wire.closed)
    }

    @Test func aHeldCallKeepsTheTimeThatTheServerSaid() {
        let line = Line(open: false)
        line.link.connect()
        line.wire.onEvent?(.waiting(.starting(minutes: 2), askAgain: 1))
        line.clock.advance(by: 1000)
        line.wire.onEvent?(.starting)
        #expect(line.states.last == .waiting(.starting(minutes: 2)))
    }

    /// Two minutes, as on the first day: one call without an answer, and one that takes a while.
    @Test func aColdStartOfTwoMinutesLooksNormal() {
        let line = Line(open: false)
        line.link.connect()
        for _ in 0..<2 {
            line.clock.advance(by: 5000)
            line.wire.onEvent?(.starting)
            line.clock.advance(by: 54_000)
            line.wire.onEvent?(.waiting(.held(isLong: true), askAgain: 1))
            line.clock.advance(by: 1000)
        }
        line.wire.accept()
        let waits = line.states.dropFirst().dropLast()
        #expect(waits.first == .waiting(.held(isLong: false)) && waits.dropFirst().allSatisfy { $0 == .waiting(.held(isLong: true)) })
        #expect(line.states.last == .connected)
    }

    @Test(arguments: [ServerWait.starting(minutes: nil), .full, .busy]) func thePatienceEnds(_ why: ServerWait) {
        let line = Line(open: false, hasLimit: true)
        line.link.connect()
        while line.clock.nowMs < 600_000 {
            if !line.wire.closed { line.wire.onEvent?(.waiting(why, askAgain: 5)) }
            line.clock.advance(by: 5000)
        }
        let asked = line.wires.count
        #expect(line.states.last == .refused(why.overWords) && (45...50).contains(asked), "four minutes, not for ever: \(asked)")
        // The way to try again asks at once, and has its own patience.
        line.link.connect()
        #expect(line.wires.count == asked + 1)
        line.wire.onEvent?(.waiting(why, askAgain: 5))
        #expect(line.states.last == .waiting(why))
        line.clock.advance(by: 5000)
        line.wire.accept()
        #expect(line.states.last == .connected)
    }

    /// Also if nothing is heard at all any more, or the server asks for an hour.
    @Test(arguments: [false, true]) func thePatienceEndsByItself(isHeld: Bool) {
        let line = Line(open: false, hasLimit: true)
        let why = isHeld ? ServerWait.held(isLong: true) : .starting(minutes: nil)
        line.link.connect()
        line.wire.onEvent?(isHeld ? .starting : .waiting(.starting(minutes: nil), askAgain: 3600))
        line.clock.advance(by: 239_999)
        #expect(line.states.last == .waiting(why))
        line.clock.advance(by: 1)
        #expect(line.states.last == .refused(why.overWords) && line.wire.closed)
        line.clock.advance(by: 4_000_000)
        #expect(line.wires.count == 1)
        line.link.connect()
        #expect(line.wires.count == 2)
    }

    /// The hosted Maximus and a server of one's own can take half an hour, and the bar promised to go on.
    @Test(arguments: [ServerWait.starting(minutes: nil), .full, .busy]) func otherServersAreWaitedForWithoutAnEnd(_ why: ServerWait) {
        let line = Line(open: false)
        line.link.connect()
        while line.clock.nowMs < 7_200_000 {
            line.wire.onEvent?(.waiting(why, askAgain: 10))
            line.clock.advance(by: 10_000)
        }
        #expect(line.states.last == .waiting(why))
        line.wire.onEvent?(.starting)
        line.clock.advance(by: 600_000)
        #expect(line.states.last != .refused(why.overWords))
        line.wire.accept()
        #expect(line.states.last == .connected)
    }

    /// Without a network, nobody can know whether the server has started.
    @Test func timeWithoutANetworkDoesNotCount() {
        let line = Line(open: false, hasLimit: true)
        line.link.connect()
        line.wire.onEvent?(.waiting(.starting(minutes: nil), askAgain: 5))
        line.clock.advance(by: 5000)
        while line.clock.nowMs < 1_800_000 {
            if !line.wire.closed { line.wire.onEvent?(.lost("No network")) }
            line.clock.advance(by: 1000)
        }
        #expect(line.states.last == .tryingAgain("No network"))
        // It goes on from there with what was left.
        line.clock.advance(by: 60_000)
        line.wire.onEvent?(.waiting(.starting(minutes: nil), askAgain: 3600))
        line.clock.advance(by: 230_000)
        #expect(line.states.last == .waiting(.starting(minutes: nil)))
        line.clock.advance(by: 10_000)
        #expect(line.states.last == .refused(ServerWait.starting(minutes: nil).overWords))
    }

    /// The clock of the app runs on while the Mac sleeps, and then all that was due comes at once.
    @Test func sleepDoesNotCount() {
        let line = Line(open: false, hasLimit: true)
        line.link.connect()
        line.wire.onEvent?(.waiting(.starting(minutes: nil), askAgain: 20_000))
        line.clock.advance(by: 100_000)
        line.clock.sleep(for: 1_800_000)
        #expect(line.states.last == .waiting(.starting(minutes: nil)))
        line.clock.advance(by: 120_000)
        #expect(line.states.last == .waiting(.starting(minutes: nil)))
        line.clock.advance(by: 25_000)
        #expect(line.states.last == .refused(ServerWait.starting(minutes: nil).overWords))
    }

    /// A large model can take ten minutes, and the server said so.
    @Test func thePatienceIsLongerIfTheServerNamesATime() {
        let line = Line(open: false, hasLimit: true)
        line.link.connect()
        var last = 0
        while line.clock.nowMs < 3_000_000 {
            if !line.wire.closed { line.wire.onEvent?(.waiting(.starting(minutes: 10), askAgain: 10)) }
            line.clock.advance(by: 10_000)
            if case .waiting = line.states.last { last = Int(line.clock.nowMs / 60_000) }
        }
        #expect((19...20).contains(last), "twice as long as it said first: \(last)")
    }

    /// Somebody has to look at it, and the bar says so. It is asked seldom.
    @Test func aServerThatCannotStartIsAskedSeldomForAsLongAsSomebodyWants() {
        let line = Line(open: false)
        line.link.connect()
        for _ in 0..<10 {
            line.wire.onEvent?(.waiting(.cannotStart, askAgain: nil))
            line.clock.advance(by: 60_000)
        }
        #expect(line.wires.count == 11)
    }

    @Test func stopEndsAStartAtAnyMoment() {
        for moment in 0..<3 {
            let line = Line(open: false)
            line.link.connect()
            if moment > 0 { line.wire.onEvent?(.starting) }
            if moment > 1 { line.wire.onEvent?(.waiting(.starting(minutes: nil), askAgain: 10)) }
            line.link.rest()
            #expect(line.wire.closed)
            let (count, states) = (line.wires.count, line.states.count)
            line.clock.advance(by: 900_000)
            #expect(line.wires.count == count && line.states.count == states, "nothing is tried or said any more")
        }
    }

    @Test func nobodyGetsAroundTheWait() {
        let line = Line(open: false)
        line.link.connect()
        line.wire.onEvent?(.waiting(.full, askAgain: 20))
        for _ in 0..<5 {
            line.link.connect()
            line.link.need(.task)
            line.link.rest()
            line.link.connect()
        }
        #expect(line.wires.count == 1 && line.states.last == .waiting(.full))
        line.clock.advance(by: 20_000)
        #expect(line.wires.count == 2, "asked once, not once for each press")
        line.wire.onEvent?(.waiting(.full, askAgain: 20))
        line.link.rest()
        line.clock.advance(by: 600_000)
        #expect(line.wires.count == 2, "nobody wants it any more")
    }

    @Test func theWaitHasLimits() {
        #expect(ServerWait.starting(minutes: nil).pauseMs(nil, spread: 1) == 10_000)
        #expect(ServerWait.starting(minutes: 3).pauseMs(10, spread: 1.2) == 12_000)
        #expect(ServerWait.cannotStart.pauseMs(5, spread: 1) == 60_000)
        #expect(ServerWait.cannotStart.pauseMs(90, spread: 1) == 90_000)
        for odd in [0, -1, Double.nan, .infinity] { #expect(ServerWait.full.pauseMs(odd, spread: 1) == 10_000) }
        #expect(ServerWait.full.pauseMs(0.001, spread: 1) == 1000 && ServerWait.full.pauseMs(1e300, spread: 1) == 3_600_000)
        #expect(ServerWait.starting(seconds: 480) == .starting(minutes: 8) && ServerWait.starting(seconds: 5) == .starting(minutes: 1))
        for odd in [nil, -1, Double.nan, 1e300] { #expect(ServerWait.starting(seconds: odd) == .starting(minutes: nil)) }
    }

    @Test(arguments: [false, true]) func aPlannedEndIsOnlyWorthAWordIfItTakesAWhile(isSlow: Bool) {
        let line = Line()
        line.clock.advance(by: 60_000)
        line.wire.onEvent?(.moved)
        #expect(line.wires.count == 2 && line.states.last == .moving && line.ups.last == false)
        line.clock.advance(by: isSlow ? 2000 : 1999)
        #expect(line.states.last == (isSlow ? .connecting : .moving))
        line.wire.accept()
        line.clock.advance(by: 5000)
        #expect(line.states.last == .connected && line.wires.count == 2)
    }

    @Test func aPlannedEndAgainAndAgainIsAFailure() {
        let line = Line()
        line.wire.onEvent?(.moved)
        #expect(line.wires.count == 1)
        guard case .tryingAgain = line.states.last else { return #expect(Bool(false)) }
    }

    @Test func aPlaceThatWasGivenAwayComesBackAfterFiveMinutesOrAWish() {
        for wishes in [false, true] {
            let line = Line()
            line.clock.advance(by: 60_000)
            line.wire.onEvent?(.waiting(.madeRoom, askAgain: nil))
            #expect(line.states.last == .waiting(.madeRoom) && line.ups.last == false)
            line.link.need(.nothing)
            line.link.connect()
            line.clock.advance(by: 299_999)
            #expect(line.wires.count == 1)
            if wishes { line.link.need(.soon) } else { line.clock.advance(by: 1) }
            #expect(line.wires.count == 2)
            line.clock.advance(by: 60_000)
            #expect(line.wires.count == 2)
        }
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

    /// Any number can come from a server. None may end the app, and an impossible one means a picture nobody has seen.
    @Test(arguments: [
        -9_223_372_036_854_775_808, -9_007_199_254_740_992, -1, 0, 0.5, 3, 9_007_199_254_740_992, 9_223_372_036_854_774_784,
        10_000_000_000_000_000_000, 1e300, -1e300,
    ] as [Double])
    func anImpossiblePictureNumberIsUnknown(_ number: Double) {
        let line = Line(perSecond: 4)
        for own in [5, 6] {
            line.show(own)
            line.clock.advance(by: 1000)
        }
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": .number(number)]))
        #expect(line.events.last == .action(["frame": 0]))
    }

    @Test(arguments: [Int.min, -1, 0, 1, Int.max]) func impossibleLimitsDoNoHarm(_ number: Int) {
        let line = Line(open: false)
        line.link.connect()
        line.wire.onEvent?(.opened(WireLimits(picturesPerSecond: number, pictureBytes: number)))
        line.show(1)
        line.clock.advance(by: 2000)
        line.show(2)
        #expect(!line.wire.closed)
    }

    /// The server tells by the number whether a picture is newer than a step, also across connections.
    @Test func numbersGoOnWithTheNextConnection() {
        let line = Line()
        line.show(5)
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        line.wire.accept()
        #expect(line.wires.map(\.startedAfter) == [0, 1])
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 1]))
        #expect(line.events.last == .action(["frame": 0]), "it has seen nothing over this connection yet")
        line.show(6)
        for (frame, own) in [(1, 0), (2, 6), (3, 0)] {
            line.wire.onEvent?(.message(topic: "maximus.action", ["frame": .number(Double(frame))]))
            #expect(line.events.last == .action(["frame": .number(Double(own))]))
        }
    }

    /// One that was on its way may have arrived, so its number is used. One that only waited has none.
    @Test(arguments: [(true, 2), (false, 1)]) func aNumberNeverStandsForTwoPictures(isUnderWay: Bool, last: Int) {
        let line = Line(perSecond: 4)
        line.show(1)
        line.clock.advance(by: 1000)
        if isUnderWay { line.wire.isStuck = true } else { line.wire.isHeld = true }
        line.show(2)
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        #expect(line.wire.startedAfter == last)
        line.link.disconnect()
        line.link.connect()
        #expect(line.wire.startedAfter == last, "nor after the person ended it")
    }

    /// The last picture can still leave while the connection ends.
    @Test func aPictureThatLeavesAtTheVeryEndKeepsItsNumber() {
        let line = Line()
        line.wire.isHeld = true
        line.wire.leavesAtTheEnd = true
        line.show(1)
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        #expect(line.wire.startedAfter == 1)
    }

    /// The server waits for a higher number than the one that the result named, so that one must not come again.
    @Test func aNumberThatAResultNamedIsNotUsedAgain() {
        let line = Line(perSecond: 4)
        line.show(1)
        line.clock.advance(by: 1000)
        line.wire.isHeld = true
        line.show(2)
        line.link.send(track: "maximus.result", payload: ["id": "a", "status": "done", "frame": 2])
        #expect(line.wire.messages.last?.message["frame"] == 2)
        line.link.drop(.password)
        #expect(line.wires.count == 2 && line.wire.startedAfter == 2)
        line.wire.accept()
        line.show(3)
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 3]))
        #expect(line.events.last == .action(["frame": 3]))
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

    /// The note about its display left, but the picture was taken back. The next picture has the same number, and the
    /// server would look for its buttons on the wrong display.
    @Test(arguments: [false, true]) func aNoteWithoutItsPictureIsPutRight(overANewConnection: Bool) {
        let line = Line(perSecond: 4)
        line.wire.isHeld = true
        line.link.send(track: "maximus.screen", payload: ["v": 1, "epoch": 3, "frame": 1, "display": 2])
        line.show(1, display: 2)
        #expect(line.wire.messages.map(\.message) == [["v": 1, "epoch": 3, "frame": 1, "display": 2]])
        line.link.drop(.stopped)
        line.link.send(track: "maximus.control", payload: ["v": 1, "epoch": 4, "event": "stop"])
        if overANewConnection {
            line.wire.onEvent?(.lost("Gone"))
            line.clock.advance(by: 500)
            line.wire.accept(perSecond: 4)
        }
        line.wire.isHeld = false
        for number in 2...3 {
            line.show(number)
            line.clock.advance(by: 1000)
        }
        #expect(line.wire.order.suffix(3) == ["maximus.screen", "picture", "picture"], "once is enough")
        #expect(line.wire.messages.last?.message == ["v": 1, "epoch": 4, "frame": 1, "display": 1])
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

    /// Picture 2 was taken after the step, and left before the result did. It is proof, so the result must not name it.
    @Test func aPictureThatOvertookTheResultIsProof() {
        let line = Line(perSecond: 4)
        line.show(1)
        line.clock.advance(by: 1000)
        line.show(2)
        line.link.send(track: "maximus.result", payload: ["id": "a", "status": "done", "frame": 1])
        #expect(line.shown == ["1", "2"] && line.wire.messages[0].message["frame"] == 1)
    }

    /// One that still waits here and was taken after the step ended has nothing to wait for.
    @Test(arguments: [false, true]) func aNewPictureIsNotHeldForAResult(isBeingEncoded: Bool) {
        let line = Line(perSecond: 4)
        line.show(1)
        if isBeingEncoded {
            line.clock.advance(by: 1000)
            line.encoder.isSlow = true
        }
        line.show(2)
        line.link.send(track: "maximus.result", payload: ["id": "a", "status": "done", "frame": 1])
        line.encoder.isSlow = false
        line.encoder.finish()
        line.clock.advance(by: isBeingEncoded ? 0 : 250)
        #expect(line.shown == ["1", "2"])
    }

    /// The old one is still being encoded, and the new one waits behind it.
    @Test func anOldPictureGivesWayToANewOneAtAResult() {
        let line = Line(perSecond: 4)
        line.encoder.isSlow = true
        line.show(1)
        line.show(2)
        line.encoder.isSlow = false
        line.link.send(track: "maximus.result", payload: ["id": "a", "status": "done", "frame": 1])
        line.encoder.finish()
        #expect(line.shown == ["2"])
    }

    /// Taken before the step ended, and here only after it. It goes out once it is clear that no newer one comes.
    @Test func aLatePictureWaitsForANewerOne() {
        let line = Line(perSecond: 10)
        line.show(1, isLate: true)
        line.clock.advance(by: 149)
        #expect(line.shown.isEmpty)
        line.clock.advance(by: 1)
        #expect(line.shown == ["1"], "nothing has changed, so it shows the screen as it is")
        line.clock.advance(by: 1000)
        line.show(2, isLate: true)
        line.clock.advance(by: 100)
        line.show(3)
        line.clock.advance(by: 1000)
        #expect(line.shown == ["1", "3"])
    }

    /// The contract wants the time of the picture, not the time at which it came.
    @Test func aPictureCarriesTheTimeItWasTaken() {
        let line = Line(perSecond: 10)
        let now = line.clock.nowMs
        for (number, taken) in [(1, now - 30), (2, nil), (3, UInt64.max)] {
            line.show(number, takenAt: taken)
            line.clock.advance(by: 1000)
        }
        #expect(line.wire.pictures.map(\.at) == [now - 30, now + 1000, now + 2000])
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

    /// An answer to a question is held back until its end. If it turns out to be a request, it comes all at once.
    @Test func aSentenceThatWasHeldBackIsNoSlowConnection() {
        let line = Line()
        let sound = FakeMicrophone.hum(64_000)
        line.wire.isStuck = true
        line.link.send(samples: sound)
        line.link.send(samples: FakeMicrophone.hum(1600))
        #expect(!line.wires[0].closed)
        for _ in 0..<22 { line.link.send(samples: FakeMicrophone.hum(1600)) }
        #expect(line.wires[0].closed, "but it does not wait any longer for the rest")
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

    /// The client cannot take back what is on its way, so its connection ends.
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

    /// It only waited, so it can be taken back, and the connection stays.
    @Test(arguments: [Dropping.password, .stopped, .appHidden, .requestOver])
    func aPictureThatOnlyWaitsIsTakenBack(why: Dropping) {
        let line = Line(perSecond: 4)
        line.show(1)
        line.clock.advance(by: 1000)
        line.wire.isHeld = true
        line.show(2)
        line.link.drop(why)
        line.clock.advance(by: 10_000)
        #expect(line.wires.count == 1 && !line.wire.closed && line.shown == ["1"])
        line.wire.isHeld = false
        line.show(3)
        #expect(line.shown == ["1", "3"])
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 2]))
        #expect(line.events.last == .action(["frame": 3]), "the picture that was taken back never had a number")
        line.link.send(track: "maximus.result", payload: ["frame": 3])
        #expect(line.wire.messages.last?.message["frame"] == 2)
    }

    /// `stop` says that everything before is over, so the server need not know what is missing.
    @Test func soundThatOnlyWaitsIsTakenBackAtStop() {
        let line = Line()
        line.wire.isHeld = true
        line.link.send(samples: FakeMicrophone.hum(3200))
        line.link.drop(.stopped)
        line.link.send(track: "maximus.control", payload: Self.stop)
        line.wire.isHeld = false
        line.clock.advance(by: 10_000)
        #expect(line.wires.count == 1 && line.wire.order == ["maximus.control"] && line.wire.samples.isEmpty)
    }

    /// "Delete that. No, wait" with only the first half heard. No `stop` follows here, so the server has to notice.
    @Test func soundThatIsTakenBackAtAPasswordFieldEndsTheConnection() {
        let line = Line()
        line.wire.isHeld = true
        line.link.send(samples: FakeMicrophone.hum(1600))
        line.link.drop(.password)
        #expect(line.wires.count == 2 && line.wires[0].closed && line.wires[0].samples.isEmpty)
    }

    /// Each piece is on its way for a moment, which is no reason to end a good connection.
    @Test(arguments: [Dropping.password, .stopped]) func soundThatIsJustLeavingMayLeave(why: Dropping) {
        let line = Line()
        line.link.send(samples: FakeMicrophone.hum(1600))
        line.wire.isWritingSound = true
        line.link.drop(why)
        line.clock.advance(by: 249)
        line.wire.isWritingSound = false
        line.clock.advance(by: 10_000)
        #expect(line.wires.count == 1 && !line.wire.closed)
    }

    /// A message is stuck, and the media wait behind it. So would `stop`, for as long as the server likes.
    @Test(arguments: ["picture", "sound"], [Dropping.password, .stopped]) func stopNeverWaitsBehindAStuckMessage(what: String, why: Dropping) {
        let line = Line()
        line.wire.isHeld = true
        if what == "picture" { line.show(1) } else { line.link.send(samples: FakeMicrophone.hum(1600)) }
        line.clock.advance(by: 50)
        line.link.drop(why)
        line.link.send(track: "maximus.control", payload: Self.stop)
        #expect(line.wires.count == 2 && line.wires[0].closed)
        line.wire.accept()
        hello(line)
        #expect(line.wire.order == ["maximus.hello", "maximus.control"])
    }

    /// Taking the picture back must not hide that nothing gets through.
    @Test(arguments: [(Dropping.requestOver, 250), (.appHidden, 50)] as [(Dropping, UInt64)]) func aPictureThatCannotLeaveShowsThatNothingDoes(why: Dropping, ms: UInt64) {
        for (wait, count) in [(ms - 1, 1), (ms, 2)] {
            let line = Line()
            line.wire.isHeld = true
            line.show(1)
            line.clock.advance(by: wait)
            line.link.drop(why)
            #expect(line.wires.count == count, "after \(wait) ms")
        }
    }

    /// One piece is being written, and the rest has not even been handed over.
    @Test func theRestOfTheSoundIsMissedAtAPasswordField() {
        let line = Line()
        line.link.send(samples: FakeMicrophone.hum(1600))
        line.wire.isWritingSound = true
        line.wire.isStuck = true
        line.link.send(samples: FakeMicrophone.hum(3200))
        line.wire.hasSound = false
        line.link.drop(.password)
        #expect(line.wires.count == 2 && line.wires[0].closed)
    }

    /// What was handed over long before the clog may count as arrived, and what came after it may not.
    @Test func whatWaitedBehindTakenBackMediaIsStillKept() {
        let line = Line()
        line.wire.isHeld = true
        line.show(1)
        line.link.send(track: "maximus.result", payload: Self.ended)
        line.clock.advance(by: 20_000)
        line.link.drop(.password)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.map(\.message).last == Self.ended)
    }

    /// The look after a quarter of a second is about one piece. New ones have their own time.
    @Test func newMediaAreNotTakenForStuckOnes() {
        let line = Line(perSecond: 10)
        line.wire.isStuck = true
        line.show(1)
        line.link.drop(.requestOver)
        line.wire.isStuck = false
        line.clock.advance(by: 249)
        line.wire.isStuck = true
        line.show(2)
        line.clock.advance(by: 1)
        #expect(line.wires.count == 1 && line.shown == ["1", "2"])
        line.wire.isStuck = false
        line.link.send(samples: FakeMicrophone.hum(1600))
        line.wire.isWritingSound = true
        line.link.drop(.stopped)
        line.clock.advance(by: 249)
        line.link.send(samples: FakeMicrophone.hum(1600))
        line.clock.advance(by: 1)
        #expect(line.wires.count == 1 && line.wire.samples.count == 3200)
    }

    /// Everything since the stuck piece may be lost, however long ago that was.
    @Test func whatWaitedBehindStuckSoundIsKept() {
        let line = Line()
        line.link.send(samples: FakeMicrophone.hum(1600))
        line.wire.isWritingSound = true
        line.link.send(track: "maximus.result", payload: Self.ended)
        line.clock.advance(by: 20_000)
        line.link.drop(.stopped)
        line.clock.advance(by: 250)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.map(\.message).last == Self.ended)
    }

    /// If it stays, `stop` is stuck behind it.
    @Test func soundThatDoesNotFinishLeavingEndsTheConnection() {
        let line = Line()
        line.link.send(samples: FakeMicrophone.hum(1600))
        line.wire.isWritingSound = true
        line.clock.advance(by: 20_000)
        line.link.drop(.stopped)
        line.link.send(track: "maximus.control", payload: Self.stop)
        line.clock.advance(by: 249)
        #expect(line.wires.count == 1)
        line.clock.advance(by: 1)
        #expect(line.wires.count == 2 && line.wires[0].closed)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.map(\.message).last == Self.stop && line.wire.samples.isEmpty)
    }

    // MARK: What the server must hear in spite of a cut

    private static let stop: JSONValue = ["v": 1, "epoch": 2, "event": "stop"]
    private static let ended: JSONValue = ["v": 1, "epoch": 1, "id": "a", "status": "unknown", "reason": "stopped"]

    /// The core gives the results, then the new epoch, at which everything is dropped, and then `stop`.
    private func stopWithSoundUnderWay(_ line: Line) {
        line.wire.isStuck = true
        line.link.send(samples: FakeMicrophone.hum(3200))
        line.link.send(track: "maximus.result", payload: Self.ended)
        line.link.drop(.stopped)
        line.link.send(track: "maximus.control", payload: Self.stop)
    }
    private func hello(_ line: Line) { line.link.send(track: "maximus.hello", payload: ["v": 1, "epoch": 2]) }

    @Test func stopAndResultsOutliveACutThatTheAppMade() {
        let line = Line()
        stopWithSoundUnderWay(line)
        #expect(line.wires.count == 2 && line.wire.order.isEmpty)
        line.wire.accept()
        #expect(line.wire.order.isEmpty, "the hello comes first")
        hello(line)
        line.link.send(track: "maximus.control", payload: ["event": "asked", "ask": 7])
        #expect(line.wire.order == ["maximus.hello", "maximus.result", "maximus.control", "maximus.control"])
        #expect(line.wire.messages[1].message == Self.ended && line.wire.messages[2].message == Self.stop)
        line.clock.advance(by: 60_000)
        #expect(line.wire.order.count == 4 && line.wire.samples.isEmpty, "once each, and no sound")
    }

    @Test func theyWaitForAsLongAsNoServerAnswers() {
        let line = Line()
        stopWithSoundUnderWay(line)
        for _ in 0..<5 {
            line.wire.onEvent?(.lost("Gone"))
            line.clock.advance(by: 15_000)
        }
        line.wire.accept()
        hello(line)
        #expect(line.wire.order == ["maximus.hello", "maximus.result", "maximus.control"])
    }

    /// The first new connection is cut as well, before anyone can know that they arrived.
    @Test func aSecondCutDoesNotLoseThem() {
        let line = Line()
        stopWithSoundUnderWay(line)
        line.wire.accept()
        hello(line)
        line.wire.isStuck = true
        line.show(1)
        line.link.drop(.appHidden)
        line.wire.accept()
        hello(line)
        #expect(line.wires.count == 3)
        #expect(line.wire.order == ["maximus.hello", "maximus.result", "maximus.control"])
    }

    @Test func requestsAreNeverSentAgain() {
        let line = Line()
        line.link.send(track: "maximus.typed", payload: ["ask": 1, "text": "delete it"])
        line.link.send(track: "maximus.control", payload: ["event": "asked", "ask": 2])
        line.link.send(track: "maximus.control", payload: ["event": "takeover"])
        line.link.send(track: "maximus.control", payload: ["event": "resume"])
        line.link.send(track: "maximus.pointer", payload: ["at": 1])
        line.link.send(track: "maximus.control", payload: ["event": "clear_memory"])
        stopWithSoundUnderWay(line)
        line.link.send(track: "maximus.typed", payload: ["ask": 3, "text": "delete it"])
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.map { $0.message["event"]?.string ?? $0.track } == ["maximus.hello", "clear_memory", "maximus.result", "stop"])
    }

    /// The hosted Maximus ends the connection at a lock and makes a new one later. The server must still forget what the person
    /// deleted, whether that was handed over just before or still waits.
    @Test(arguments: [true, false]) func aClearMemoryOutlivesARest(_ isUp: Bool) {
        let line = Line()
        if !isUp { line.wire.onEvent?(.lost("Gone")) }
        line.link.send(track: "maximus.control", payload: ["event": "clear_memory"])
        line.link.send(track: "maximus.typed", payload: ["ask": 1, "text": "delete it"])
        line.link.rest()
        line.link.rest()
        line.clock.advance(by: 3_600_000)
        line.link.connect()
        line.wire.accept()
        #expect(line.wire.messages.isEmpty, "the hello comes first")
        hello(line)
        #expect(line.wire.messages.dropFirst().map(\.message) == [["event": "clear_memory"]])
    }

    @Test func aClearMemoryThatArrivedLongBeforeARestIsNotRepeated() {
        let line = Line()
        line.link.send(track: "maximus.control", payload: ["event": "clear_memory"])
        line.clock.advance(by: 300_000)
        line.link.rest()
        line.link.connect()
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.count == 1)
    }

    /// A ping shows every few seconds that everything before it was read, or the connection counts as lost.
    @Test func whatSurelyArrivedIsNotSentAgain() {
        let line = Line()
        line.link.send(track: "maximus.result", payload: ["id": "old"])
        line.clock.advance(by: 20_000)
        stopWithSoundUnderWay(line)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.compactMap { $0.message["id"]?.string } == ["a"])
    }

    /// The server may go on sending while nothing gets to it. Then a ping proves nothing about what waits behind the picture.
    @Test(arguments: ["picture", "sound"]) func whatWaitsBehindSomethingStuckIsKeptHoweverOldItIs(_ what: String) {
        let line = Line()
        line.link.send(track: "maximus.result", payload: ["id": "old"])
        line.clock.advance(by: 20_000)
        line.wire.isStuck = true
        if what == "picture" { line.show(1) } else { line.link.send(samples: FakeMicrophone.hum(1600)) }
        line.link.send(track: "maximus.control", payload: ["event": "clear_memory"])
        line.clock.advance(by: 60_000)
        line.link.drop(.stopped)
        line.link.send(track: "maximus.control", payload: Self.stop)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.dropFirst().map(\.message) == [["event": "clear_memory"], Self.stop])
    }

    /// The server would forget all that came since.
    @Test(arguments: ["cut", "slow sound", "full"]) func anOldClearMemoryIsNeverRepeated(_ why: String) {
        let line = Line()
        line.link.send(track: "maximus.control", payload: ["event": "clear_memory"])
        line.clock.advance(by: 3_600_000)
        switch why {
        case "cut":
            line.wire.isStuck = true
            line.show(1)
            line.link.drop(.stopped)
        case "slow sound":
            line.wire.isStuck = true
            for _ in 0..<25 { line.link.send(samples: FakeMicrophone.hum(1600)) }
        default:
            line.wire.error = .full
            line.link.send(track: "maximus.pointer", payload: ["at": 1])
        }
        #expect(line.ups.last == false)
        line.clock.advance(by: 1000)
        line.wire.accept()
        hello(line)
        #expect(line.wire.order == ["maximus.hello"])
    }

    @Test func theirOrderStaysWhenOnlySomeWereTaken() {
        let line = Line()
        line.wire.isStuck = true
        line.show(1)
        line.link.send(track: "maximus.result", payload: ["id": "first"])
        line.wire.error = .closed
        line.link.send(track: "maximus.result", payload: ["id": "second"])
        line.link.drop(.stopped)
        line.link.send(track: "maximus.control", payload: Self.stop)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.dropFirst().map(\.message) == [["id": "first"], ["id": "second"], Self.stop])
    }

    /// The client library tells of the end only after all that came before it, which can take a while.
    @Test func aConnectionThatTakesNothingMoreIsOverSoon() {
        let line = Line()
        line.wire.error = .closed
        line.link.send(track: "maximus.control", payload: Self.stop)
        #expect(line.ups.last == true)
        line.clock.advance(by: 1000)
        #expect(line.ups.last == false, "or steps from a dead connection would still count")
        line.clock.advance(by: 15_000)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.last?.message == Self.stop)
    }

    @Test func thereIsAnEndToWhatIsKept() {
        let line = Line()
        line.wire.error = .closed
        for number in 0..<2000 { line.link.send(track: "maximus.result", payload: ["id": .number(Double(number))]) }
        line.clock.advance(by: 16_000)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.count == 1 + ServerConnection.mostFacts && line.wire.messages.last?.message == ["id": 1999])
    }

    /// The core says itself what is unfinished then, and the server takes such steps as unknown.
    @Test func afterALostConnectionNothingIsSentAgain() {
        let line = Line()
        line.link.send(track: "maximus.result", payload: Self.ended)
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        line.wire.accept()
        hello(line)
        #expect(line.wire.order == ["maximus.hello"])
    }

    /// The network drops again before what is sent again has arrived. Nobody else would tell the server.
    @Test(arguments: ["lost", "refused", "cut"]) func whatIsSentAgainSurvivesASecondEnd(_ how: String) {
        let line = Line()
        let forget: JSONValue = ["epoch": 1, "event": "clear_memory"]
        line.wire.isStuck = true
        line.show(1)
        line.link.send(track: "maximus.control", payload: forget)
        line.link.send(track: "maximus.result", payload: Self.ended)
        line.link.drop(.password)
        for round in 0..<3 {
            line.wire.accept()
            hello(line)
            #expect(line.wire.messages.dropFirst().map(\.message) == [forget, Self.ended], "round \(round)")
            line.link.send(track: "maximus.result", payload: ["id": "new"])
            line.clock.advance(by: 1000)
            switch how {
            case "lost": line.wire.onEvent?(.lost("Gone"))
            case "refused":
                line.wire.onEvent?(.refused("No"))
                line.link.connect()
            default:
                line.wire.isStuck = true
                line.show(2)
                line.link.drop(.password)
                line.wire.accept()
                hello(line)
                #expect(line.wire.messages.dropFirst().map(\.message) == [forget, Self.ended, ["id": "new"]])
                return
            }
            line.clock.advance(by: 15_000)
        }
    }

    /// Over a connection that drops again and again, the server would forget all it learns in between, for ever.
    @Test func whatIsSentAgainAgainAndAgainComesToAnEnd() {
        let line = Line()
        line.wire.isStuck = true
        line.show(1)
        line.link.send(track: "maximus.control", payload: ["event": "clear_memory"])
        line.link.drop(.password)
        var times = 0
        for _ in 0..<20 {
            line.wire.accept()
            hello(line)
            if line.wire.order.contains("maximus.control") { times += 1 }
            line.clock.advance(by: 10_000)
            line.wire.onEvent?(.lost("Gone"))
            line.clock.advance(by: 15_000)
        }
        #expect(times == ServerConnection.mostRepeats)
    }

    /// It surely arrived, and would make the server forget what it learned since.
    @Test func whatWasSentAgainLongAgoIsOver() {
        let line = Line()
        line.wire.isStuck = true
        line.show(1)
        line.link.send(track: "maximus.control", payload: ["event": "clear_memory"])
        line.link.drop(.password)
        line.wire.accept()
        hello(line)
        line.clock.advance(by: ServerConnection.doubtMs + 1)
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 15_000)
        line.wire.accept()
        hello(line)
        #expect(line.wire.order == ["maximus.hello"])
    }

    /// The client library ended it, so the app did, and what it had taken may never have left.
    @Test func anEndByTheAppsOwnSideKeepsThem() {
        let line = Line()
        line.link.send(track: "maximus.control", payload: Self.stop)
        line.wire.onEvent?(.ended("The server sent too much at once"))
        #expect(line.ups.last == false)
        line.clock.advance(by: 500)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.dropFirst().map(\.message) == [Self.stop])
    }

    /// The connection takes nothing more, and why it ended is not known in time.
    @Test func anEndWithoutAReasonKeepsThemAll() {
        let line = Line()
        line.link.send(track: "maximus.result", payload: Self.ended)
        line.wire.error = .closed
        line.link.send(track: "maximus.control", payload: Self.stop)
        line.clock.advance(by: 1000)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.dropFirst().map(\.message) == [Self.ended, Self.stop])
    }

    /// The server takes a picture with a higher number as proof of what the step did. One from the old connection is none.
    @Test func aResultThatIsSentAgainAsksForANewPicture() {
        let line = Line(perSecond: 4)
        for number in 1...5 {
            line.show(number)
            line.clock.advance(by: 1000)
        }
        line.link.send(track: "maximus.result", payload: ["id": "a", "frame": 5])
        #expect(line.wire.messages.last?.message["frame"] == 5)
        line.wire.isStuck = true
        line.show(6)
        line.link.drop(.password)
        line.wire.accept()
        hello(line)
        #expect(line.wire.startedAfter == 6)
        #expect(line.wire.messages.last?.message == ["id": "a", "frame": 6])
    }

    @Test func aFullQueueKeepsThemToo() {
        let line = Line()
        line.wire.error = .full
        line.link.send(track: "maximus.control", payload: Self.stop)
        line.clock.advance(by: 500)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.last?.message == Self.stop)
    }

    /// The connection has ended, but nobody has said so yet.
    @Test func whatAClosingConnectionRefusesIsKept() {
        let line = Line()
        line.link.send(track: "maximus.result", payload: ["id": "taken"])
        line.wire.error = .closed
        line.link.send(track: "maximus.result", payload: Self.ended)
        line.link.send(track: "maximus.control", payload: Self.stop)
        line.link.send(track: "maximus.typed", payload: ["ask": 1, "text": "delete it"])
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        line.wire.accept()
        hello(line)
        #expect(line.wire.messages.dropFirst().map(\.message) == [Self.ended, Self.stop])
    }

    @Test func theyDoNotOutliveAnEndForGood() {
        let line = Line()
        stopWithSoundUnderWay(line)
        line.link.disconnect()
        line.link.connect()
        line.wire.accept()
        hello(line)
        #expect(line.wire.order == ["maximus.hello"])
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
