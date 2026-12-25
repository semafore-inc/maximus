import Foundation
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusLink

/// When only what changed is sent, and when a full picture has to go. In these names, `full 5` is a full picture and `+6` is
/// what changed since the one before.
@MainActor struct ChangedAreasTests {
    private func line() -> Line {
        let line = Line(perSecond: 10, takesAreas: true)
        line.show(1)
        line.clock.advance(by: 100)
        return line
    }

    private func show(_ line: Line, _ number: Int, display: Int = 1, isFull: Bool = false) {
        line.show(number, display: display, isFull: isFull)
        line.clock.advance(by: 200)
    }

    @Test func aServerThatDoesNotOfferItGetsOnlyFullPictures() {
        let line = Line(perSecond: 10)
        for number in 1...3 { show(line, number) }
        #expect(line.shown == ["1", "2", "3"])
        #expect(line.encoder.orders.allSatisfy { !$0.isFollowed && $0.basis == nil })
    }

    @Test func aFullPictureGoesFirstAndEachOneHasItsOwnNumberAndTime() {
        let line = line()
        for number in [2, 5, 6] {
            line.show(number, takenAt: line.clock.nowMs, isFull: false)
            line.clock.advance(by: 200)
        }
        #expect(line.shown == ["full 1", "+2", "+5", "+6"])
        #expect(line.wire.pictures.map(\.at) == [10_000, 10_100, 10_300, 10_500])
        for (server, own) in [(1, 1), (2, 2), (3, 5), (4, 6)] {
            line.wire.onEvent?(.message(topic: "maximus.action", ["frame": .number(Double(server))]))
            #expect(line.events.last == .action(["frame": .number(Double(own))]))
        }
    }

    @Test func theLibraryCanAskForAFullOne() {
        let line = line()
        line.wire.needsWhole = true
        show(line, 2)
        show(line, 3)
        #expect(line.shown == ["full 1", "full 2", "+3"])
    }

    /// The server asks while the areas are being made, or the library only says so when it gets them.
    @Test(arguments: [true, false]) func areasThatAreOfNoUseGoAsAFullPicture(isKnown: Bool) {
        let line = line()
        line.encoder.isSlow = true
        line.show(2, display: 1, takenAt: 10_050, isFull: false)
        if isKnown { line.wire.needsWhole = true } else { line.wire.refusesAreas = true }
        line.encoder.finish()
        #expect(line.shown == ["full 1"])
        line.encoder.finish()
        #expect(line.shown == ["full 1", "full 2"] && line.wire.pictures[1].at == 10_050)
        #expect(line.wire.lastPicture == 2, "the one that was refused took no number")
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 2]))
        #expect(line.events.last == .action(["frame": 2]))
    }

    @Test func aNewerPictureTakesThePlaceOfAreasThatWereRefused() {
        let line = line()
        line.encoder.isSlow = true
        line.show(2, isFull: false)
        line.wire.refusesAreas = true
        line.show(3, isFull: false)
        line.encoder.finish()
        line.encoder.finish()
        #expect(line.shown == ["full 1", "full 3"])
    }

    /// After a start, and after other apps were left out.
    @Test func whatTheScreenWantsInFullIsNeverSentAsAreas() {
        let line = line()
        show(line, 2, isFull: true)
        // Replaced before it could leave.
        line.wire.isStuck = true
        show(line, 3)
        show(line, 4, isFull: true)
        show(line, 5)
        line.wire.isStuck = false
        line.clock.advance(by: 200)
        show(line, 6)
        #expect(line.shown == ["full 1", "full 2", "+3", "full 5", "+6"])
    }

    @Test func areasThatWereBeingMadeDoNotCountAsTheFullPicture() {
        let line = line()
        line.encoder.isSlow = true
        line.show(2, isFull: false)
        line.show(3, isFull: true)
        line.encoder.finish()
        line.encoder.isSlow = false
        line.show(4, isFull: false)
        line.clock.advance(by: 200)
        #expect(line.shown == ["full 1", "+2", "full 4"])
    }

    @Test func anotherDisplayBeginsWithAFullPicture() {
        let line = line()
        for (number, display) in [(2, 2), (3, 2), (4, 1), (5, 1)] { show(line, number, display: display) }
        #expect(line.shown == ["full 1", "full 2", "+3", "full 4", "+5"])
    }

    /// Nothing that was dropped may be built on, or compared with.
    @Test(arguments: Dropping.allCases) func afterDroppingAFullPictureGoesFirst(_ why: Dropping) {
        let line = line()
        show(line, 2)
        line.link.drop(why)
        show(line, 3)
        show(line, 4)
        #expect(line.wires.count == 1 && line.shown == ["full 1", "+2", "full 3", "+4"])
    }

    @Test func droppingWhileAreasAreMadeSendsNothing() {
        let line = line()
        line.encoder.isSlow = true
        line.show(2, isFull: false)
        line.link.drop(.password)
        line.encoder.finish()
        line.clock.advance(by: 1000)
        #expect(line.shown == ["full 1"])
    }

    @Test func aNewConnectionBeginsWithAFullPicture() {
        let line = line()
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        line.wire.accept(perSecond: 10, takesAreas: true)
        show(line, 2)
        show(line, 3)
        #expect(line.shown == ["full 2", "+3"])
    }

    // MARK: When the server cannot use what it has

    /// The client library drops areas that wait then, and the next picture gets their number.
    @Test(arguments: [true, false]) func areasThatTheLibraryDroppedTakeNoNumber(tells: Bool) {
        let line = line()
        line.wire.isHeld = true
        line.show(2, isFull: false)
        #expect(line.shown == ["full 1", "+2"])
        line.wire.refresh(tells: tells)
        line.wire.isHeld = false
        // Before any other picture: the server has seen only the first.
        line.link.send(track: "maximus.result", payload: ["id": "a", "frame": 2])
        #expect(line.wire.messages.last?.message["frame"] == 1)
        line.show(3, isFull: false)
        line.clock.advance(by: 200)
        #expect(line.shown == ["full 1", "full 3"])
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 2]))
        #expect(line.events.last == .action(["frame": 3]))
        show(line, 4)
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 3]))
        #expect(line.events.last == .action(["frame": 4]))
    }

    /// A result already named the number, so the server would not take the next picture with it for a new one.
    @Test func aNumberThatWasNamedIsNotGivenToAnotherPicture() {
        let line = line()
        line.wire.isHeld = true
        line.show(2, isFull: false)
        line.link.send(track: "maximus.result", payload: ["id": "a", "frame": 2])
        #expect(line.wire.messages.last?.message["frame"] == 2)
        line.wire.refresh()
        #expect(line.wires.count == 2 && line.wire.startedAfter == 2)
    }

    /// The system gives no picture while nothing changes, and the server would wait for ever.
    @Test func aStillScreenIsSentAgainInFull() {
        let line = line()
        line.show(2, takenAt: 10_100, isFull: false)
        line.clock.advance(by: 1000)
        line.wire.refresh()
        #expect(line.shown == ["full 1", "+2"], "a newer one may be about to come")
        line.clock.advance(by: 1000)
        #expect(line.shown == ["full 1", "+2", "full 2"] && line.wire.pictures[2].at == 10_100)
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 3]))
        #expect(line.events.last == .action(["frame": 2]), "it is the same picture of the screen")
        line.clock.advance(by: 20_000)
        #expect(line.wire.pictures.count == 3)
    }

    @Test func aNewerPictureGoesInsteadOfTheOldOne() {
        let line = line()
        show(line, 2)
        line.wire.refresh()
        show(line, 3)
        line.clock.advance(by: 1000)
        #expect(line.shown == ["full 1", "+2", "full 3"])
    }

    @Test(arguments: Dropping.allCases) func whatWasDroppedIsNotSentAgain(_ why: Dropping) {
        let line = line()
        show(line, 2)
        line.wire.refresh()
        line.link.drop(why)
        line.wire.refresh()
        line.clock.advance(by: 1000)
        #expect(line.shown == ["full 1", "+2"])
    }

    /// The server would take the old picture for what is on the screen now.
    @Test func anOldPictureNeverStandsInForOneThatDidNotFit() {
        let line = line()
        show(line, 2)
        line.encoder.fails = true
        show(line, 3)
        line.encoder.fails = false
        line.wire.refresh()
        line.clock.advance(by: 1000)
        #expect(line.shown == ["full 1", "+2"])
    }

    @Test func aNewConnectionIsNotAskedForAnOldPicture() {
        let line = line()
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        line.wire.accept(perSecond: 10, takesAreas: true)
        line.wire.refresh()
        line.clock.advance(by: 1000)
        #expect(line.shown == [])
    }

    // MARK: The largest picture

    @Test func theServerCanAskForSmallerPictures() {
        let line = Line(perSecond: 10)
        line.show(1)
        line.wire.onEvent?(.message(topic: "maximus.ready", ["v": 1, "picture": ["width": 1280, "height": 800]]))
        line.clock.advance(by: 200)
        line.show(2)
        line.wire.onEvent?(.lost("Gone"))
        line.clock.advance(by: 500)
        line.wire.accept(perSecond: 10)
        line.show(3)
        #expect(line.encoder.orders.map(\.limit) == [nil, PictureSize(width: 1280, height: 800), nil], "it counts for one connection")
    }

    @Test(arguments: [
        nil, "small", ["width": 1280], ["width": 1280, "height": 0], ["width": -1, "height": 800], ["width": 1, "height": 1],
        ["width": 1280.5, "height": 800], ["width": 1e300, "height": 800], ["width": "1280", "height": "800"],
    ] as [JSONValue?]) func aSizeThatMakesNoSenseIsNoLimit(_ size: JSONValue?) {
        #expect(PictureSize(size) == nil)
    }
}
