import Foundation
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusLink

/// A sharp view of a part of the screen, on its way to the server. The picture is made up, and so is the network.
@MainActor struct DetailTests {
    private let part = ScreenPart(x: 400.4, y: 300.6, width: 200, height: 150)

    private func line(detail: JSONValue? = ["bytes": 30_000]) -> Line {
        let line = Line(perSecond: 10)
        var ready: [String: JSONValue] = ["v": 1, "epoch": 3, "resume": "r", "resumed": false]
        ready["detail"] = detail
        line.wire.onEvent?(.message(topic: "maximus.ready", .object(ready)))
        // The core names the epoch in what it sends.
        line.link.send(track: "maximus.view", payload: ["v": 1, "epoch": 3, "view": "request"])
        line.show(1)
        line.clock.advance(by: 200)
        line.show(5)
        line.clock.advance(by: 200)
        return line
    }

    private func detail(look: String? = "k7", frame: Int = 5) -> CapturedDetail {
        CapturedDetail(image: FakeScreen.picture(shade: 0.3, size: 40)!, display: 2, part: part, frame: frame, look: look)
    }

    private func parts(_ line: Line) -> [JSONValue] { line.wire.messages.filter { $0.track == "maximus.detail" }.map(\.message) }

    @Test func aServerThatDidNotAskForDetailsGetsNone() {
        for said in [nil, true, ["bytes": "many"], ["bytes": 100], ["bytes": -5], [:]] as [JSONValue?] {
            let line = line(detail: said)
            line.link.send(detail())
            #expect(parts(line).isEmpty && line.encoder.count == 2, "\(String(describing: said))")
        }
    }

    @Test func aDetailLeavesInPartsThatEachFitIntoOneMessage() throws {
        let line = line()
        let jpeg = Data((0..<20_000).map { UInt8(truncatingIfNeeded: $0 &* 31) })
        line.encoder.stills = [jpeg]
        line.link.send(detail())
        #expect(line.encoder.orders.last?.maxBytes == 30_000 && line.encoder.orders.last?.isFollowed == false)
        let sent = parts(line)
        #expect(sent.count == 3)
        #expect(sent.allSatisfy { $0["v"] == 1 && $0["epoch"] == 3 && $0["detail"] == sent[0]["detail"] && $0["of"] == 3 })
        #expect(sent.map { $0["part"]?.int } == [0, 1, 2])
        #expect(sent.allSatisfy { ($0["data"]?.string?.utf8.count ?? .max) <= 12_000 })
        #expect(Data(base64Encoded: sent.compactMap { $0["data"]?.string }.joined()) == jpeg)
        let first = sent[0]
        #expect(first["frame"] == 2, "the server's number of the app's picture 5")
        #expect(first["display"] == 2 && first["x"] == 400 && first["y"] == 301 && first["w"] == 200 && first["h"] == 150)
        #expect(first["width"] == 40 && first["height"] == 40 && first["look"] == "k7")
        #expect(sent[1]["frame"] == nil && sent[1]["look"] == nil)
    }

    @Test func aDetailThatTheDeviceAddedByItselfNamesNoQuestion() {
        let line = line()
        line.link.send(detail(look: nil))
        #expect(parts(line).count == 1 && parts(line)[0]["look"] == nil && parts(line)[0]["of"] == 1)
    }

    @Test func theLargestThatAServerMayAskForFitsIntoSixteenParts() {
        let line = line(detail: ["bytes": 1e12])
        line.link.send(detail())
        #expect(line.encoder.orders.last?.maxBytes == 144_000)
    }

    @Test func aDetailThatCannotBeMadeSmallEnoughIsLeftOutWithoutAWord() {
        let line = line()
        line.encoder.fails = true
        line.link.send(detail())
        #expect(parts(line).isEmpty)
        #expect(!line.events.contains { if case .problem = $0 { true } else { false } })
    }

    @Test func whatIsDroppedWhileItIsBeingMadeNeverLeaves() {
        let line = line()
        line.encoder.isSlow = true
        line.link.send(detail())
        line.link.drop(.appHidden)
        line.encoder.finish()
        #expect(parts(line).isEmpty)
    }

    @Test func onlyTheNewestDetailIsMade() {
        let line = line()
        line.encoder.isSlow = true
        line.link.send(detail(look: "old"))
        line.link.send(detail(look: "new"))
        line.encoder.finish()
        #expect(parts(line).map { $0["look"]?.string } == ["new"])
    }

    /// The parts wait in the client library, and cannot be taken back from there.
    @Test(arguments: [Dropping.appHidden, .password, .away]) func aDetailThatMayStillWaitEndsTheConnectionWhenItMustNotLeave(why: Dropping) {
        let line = line()
        line.link.send(detail())
        #expect(parts(line).count == 1)
        line.clock.advance(by: 1000)  // a slow connection
        line.link.drop(why)
        #expect(line.wires.count == 2 && line.wires[0].closed)
    }

    @Test func aDetailThatLeftAWhileAgoEndsNothing() {
        let line = line()
        line.link.send(detail())
        line.clock.advance(by: ServerConnection.detailLeaveMs)
        line.link.drop(.appHidden)
        #expect(line.wires.count == 1)
    }

    @Test func withoutAConnectionNothingIsMade() {
        let line = Line(open: false)
        line.link.send(detail())
        #expect(line.encoder.count == 0)
    }

    @Test func theNextConnectionHasToAskAgain() {
        let line = line()
        line.wire.onEvent?(.lost("gone"))
        line.clock.advance(by: 60_000)
        line.wire.accept(perSecond: 10)
        line.link.send(detail())
        #expect(parts(line).isEmpty)
    }

    @Test func theServerCanAskForALook() {
        let line = line()
        let ask: JSONValue = ["v": 1, "epoch": 3, "look": "k7", "display": 1, "x": 400, "y": 300, "w": 200, "h": 150]
        line.wire.onEvent?(.message(topic: "maximus.look", ask))
        #expect(line.events.last == .look(ask))
        #expect(WireEvent.topics.contains("maximus.look"))
    }

    @Test func theNumbersOfTheServerArePassedOn() {
        let line = line()
        var events: [ServerEvent] = []
        line.link.onEvent = { events.append($0) }
        let told: JSONValue = ["v": 1, "epoch": 3, "pictures": 3, "picture_age_ms": 180]
        line.wire.onEvent?(.message(topic: "maximus.speed", told))
        #expect(events.contains { if case .speed(let message) = $0 { message == told } else { false } })
        #expect(WireEvent.topics.contains("maximus.speed"))
    }
}
