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
