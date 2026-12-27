import MaximusKit
import Testing

@testable import MaximusLink

/// What the connection adds to the live view: how often a picture leaves, and which one the server has seen.
@MainActor struct LiveViewLinkTests {
    private func seen(_ line: Line, _ frame: Int) -> Int? {
        line.wire.onEvent?(.message(topic: "maximus.seen", ["v": 1, "epoch": 1, "frame": .number(Double(frame)), "rate": 5]))
        guard case .seen(let message)? = line.events.last else { return nil }
        #expect(message["rate"] == 5 && message["epoch"] == 1)
        return message["frame"]?.int
    }

    @Test func theServerIsHeard() { #expect(WireEvent.topics.contains("maximus.seen")) }

    @Test func theServerSaysWhetherItHears() {
        #expect(WireEvent.topics.contains("maximus.voice"))
        let line = Line()
        for voice in [false, true] {
            line.wire.onEvent?(.message(topic: "maximus.voice", ["v": 1, "epoch": 3, "voice": .bool(voice)]))
            #expect(line.events.last == .voice(voice))
        }
        // It says nothing, so nothing changes.
        for message in [["v": 1, "epoch": 3], ["v": 1, "voice": "no"], ["v": 1, "voice": 0]] as [JSONValue] {
            line.wire.onEvent?(.message(topic: "maximus.voice", message))
        }
        #expect(line.events.count { if case .voice = $0 { true } else { false } } == 2)
    }

    @Test func noMoreThanTheRateLeavesAndTheNewestIsNeverLost() {
        let line = Line(perSecond: 100)
        line.link.pace(2)
        var left: [UInt64] = []
        func pass(_ ms: UInt64) {
            for _ in 0..<ms {
                if line.shown.count > left.count { left.append(line.clock.nowMs) }
                line.clock.advance(by: 1)
            }
        }
        for number in 1...10 {
            line.show(number)
            pass(100)
        }
        pass(1000)
        #expect(line.shown.last == "10" && left.count == line.shown.count)
        #expect(zip(left, left.dropFirst()).allSatisfy { $1 >= $0 + 500 }, "\(left)")
        let before = line.shown.count
        line.clock.advance(by: 100_000)
        #expect(line.shown.count == before, "a still screen sends nothing")
        line.link.pace(nil)
        for number in 11...13 {
            line.show(number)
            line.clock.advance(by: 10)
        }
        #expect(line.shown.suffix(3) == ["11", "12", "13"])
    }

    @Test(arguments: [0, -5, Int.min, Int.max]) func aStrangeRateIsNoProblem(_ rate: Int) {
        let line = Line(perSecond: 100)
        line.link.pace(rate)
        line.show(1)
        line.clock.advance(by: 1000)
        line.show(2)
        line.clock.advance(by: 1000)
        #expect(line.shown == ["1", "2"])
    }

    @Test func theCoreHearsItsOwnNumbers() {
        let line = Line(perSecond: 100)
        line.show(41)
        line.clock.advance(by: 100)
        line.show(47)
        line.clock.advance(by: 100)
        #expect(seen(line, 1) == 41)
        #expect(seen(line, 2) == 47)
        #expect(seen(line, 3) == 0, "there was no such picture")
        #expect(seen(line, -1) == 0)
    }

    // MARK: The names of the controls

    private func give(_ line: Line, namesFor frame: Int) {
        line.link.send(track: "maximus.names", payload: ["v": 1, "epoch": 1, "frame": .number(Double(frame)), "controls": []])
    }
    private func names(_ line: Line) -> [Int?] { line.wire.messages.filter { $0.track == "maximus.names" }.map { $0.message["frame"]?.int } }

    @Test func namesGoWithTheNumberThatTheServerKnows() {
        let line = Line(perSecond: 100)
        line.show(41)
        line.clock.advance(by: 100)
        line.show(47)
        line.clock.advance(by: 100)
        give(line, namesFor: 41)
        give(line, namesFor: 47)
        give(line, namesFor: 44)
        line.clock.advance(by: 100)
        #expect(names(line) == [1, 2], "picture 44 never left")
    }

    @Test func namesWaitForTheirPictureAndNeverGoWithAnother() {
        let line = Line(perSecond: 1)
        line.show(1)
        line.clock.advance(by: 100)
        line.show(2)
        give(line, namesFor: 2)
        line.clock.advance(by: 100)
        #expect(names(line).isEmpty, "the picture waits")
        line.clock.advance(by: 1000)
        #expect(names(line) == [2])
        line.show(3)
        give(line, namesFor: 3)
        line.show(4)
        line.clock.advance(by: 3000)
        #expect(names(line) == [2], "picture 4 went instead")
    }

    /// The next picture gets the number of one that was taken back.
    @Test func namesOfAPictureThatIsTakenBackGoNowhere() {
        let line = Line(perSecond: 100)
        line.wire.isHeld = true
        line.show(1)
        give(line, namesFor: 1)
        line.clock.advance(by: 50)
        #expect(names(line).isEmpty)
        line.link.drop(.requestOver)
        line.wire.isHeld = false
        line.show(2)
        line.clock.advance(by: 1000)
        #expect(names(line).isEmpty)
    }

    @Test func aListThatDoesNotFitEndsNoConnection() {
        for error in [WireError.tooLarge, .full] {
            let line = Line(perSecond: 100)
            line.show(1)
            line.clock.advance(by: 100)
            line.wire.error = error
            let before = line.events.count
            give(line, namesFor: 1)
            line.clock.advance(by: 100)
            #expect(!line.wire.closed && line.events.count == before)
        }
    }

    /// The core knows of every picture. If the last one was dropped here, the server would count as silent on a still screen.
    @Test func aPictureThatNeverLeftDoesNotCountAgainstTheServer() {
        let line = Line(perSecond: 1)
        line.show(1)
        line.show(2)
        #expect(seen(line, 1) == 1, "the second one still waits")
        line.link.drop(.appHidden)
        #expect(seen(line, 1) == 2)
        // What an earlier connection had is over with it.
        line.wire.onEvent?(.lost("gone"))
        line.clock.advance(by: 1000)
        line.wire.accept()
        #expect(seen(line, 1) == 0)
    }
}
