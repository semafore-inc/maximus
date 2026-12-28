import Foundation
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusLink

/// A picture that shows what the person or a step just did leaves as soon as the server takes one. Nothing here is a real
/// screen or network.
@MainActor struct FreshPictureTests {
    /// A server that takes ten a second, in a live view that asked for one a second.
    private func slowView() -> Line {
        let line = Line(perSecond: 10)
        line.link.pace(1)
        line.show(1, takenAt: line.clock.nowMs)
        line.clock.advance(by: 200)
        return line
    }

    @Test func withoutAWishThePictureWaitsForThePaceOfTheLiveView() {
        let line = slowView()
        line.show(2, takenAt: line.clock.nowMs)
        line.clock.advance(by: 700)
        #expect(line.shown == ["1"])
        line.clock.advance(by: 200)
        #expect(line.shown == ["1", "2"])
    }

    @Test func afterInputOrAStepTheNextPictureLeavesAtOnce() {
        let line = slowView()
        line.link.fresh(from: line.clock.nowMs)
        line.clock.advance(by: 30)
        line.show(2, takenAt: line.clock.nowMs)
        line.clock.advance(by: 1)
        #expect(line.shown == ["1", "2"])
        line.show(3, takenAt: line.clock.nowMs)
        line.clock.advance(by: 700)
        #expect(line.shown == ["1", "2"], "the wish was for one picture")
    }

    @Test func theServerNeverGetsMoreThanItTakes() {
        let line = Line(perSecond: 4)
        line.show(1, takenAt: line.clock.nowMs)
        line.clock.advance(by: 10)
        line.link.fresh(from: line.clock.nowMs)
        line.show(2, takenAt: line.clock.nowMs)
        line.clock.advance(by: 239)
        #expect(line.shown == ["1"])
        line.clock.advance(by: 1)
        #expect(line.shown == ["1", "2"])
    }

    @Test func aPictureFromBeforeIsHeldForAMomentSoThatTheNewOneGetsItsPlace() {
        let line = slowView()
        line.show(2, takenAt: line.clock.nowMs)
        line.clock.advance(by: 790)
        line.link.fresh(from: line.clock.nowMs)
        line.clock.advance(by: 20)
        #expect(line.shown == ["1"], "it would take the place of the one that shows what happened")
        line.show(3, takenAt: line.clock.nowMs)
        line.clock.advance(by: 1)
        #expect(line.shown == ["1", "3"])
    }

    @Test func ifNothingChangesTheOldPictureStillGoes() {
        let line = slowView()
        line.show(2, takenAt: line.clock.nowMs)
        line.clock.advance(by: 790)
        line.link.fresh(from: line.clock.nowMs)
        line.clock.advance(by: ServerConnection.settleMs + 1)
        #expect(line.shown == ["1", "2"])
    }

    @Test func theWishDoesNotLast() {
        let line = slowView()
        line.link.fresh(from: line.clock.nowMs)
        line.clock.advance(by: ServerConnection.freshMs + 1)
        line.show(2, takenAt: line.clock.nowMs)
        line.clock.advance(by: 1)
        line.show(3, takenAt: line.clock.nowMs)
        line.clock.advance(by: 500)
        #expect(line.shown == ["1", "2"], "the second waits for the pace again, and the first was due anyway")
    }

    @Test func aWishWithoutAConnectionIsNoProblem() {
        let line = Line(open: false)
        line.link.fresh(from: 5)
        line.link.connect()
        line.wire.accept(perSecond: 10)
        line.show(1)
        line.clock.advance(by: 1)
        #expect(line.shown == ["1"])
    }

    // MARK: The part that matters first

    @Test func theEncoderIsToldWhatMattersAndTheRestOfThePictureFollowsByItself() {
        let line = Line(perSecond: 10, takesAreas: true)
        line.show(1)
        line.clock.advance(by: 100)
        line.encoder.partial = 1
        var frame = CapturedFrame(number: 2, display: 1, image: FakeScreen.picture(shade: 0.5, size: 2)!, changed: [], isFull: false, takenAt: line.clock.nowMs)
        frame.focus = [ScreenPart(x: 100, y: 100, width: 200, height: 200)]
        line.link.send(frame)
        #expect(line.encoder.orders.last?.focus == frame.focus)
        #expect(line.shown == ["full 1", "+2"])
        line.clock.advance(by: 99)
        #expect(line.shown == ["full 1", "+2"])
        line.clock.advance(by: 1)
        #expect(line.shown == ["full 1", "+2", "+2"], "the same picture again, for what was left out")
        line.clock.advance(by: 1000)
        #expect(line.shown.count == 3)
        line.wire.onEvent?(.message(topic: "maximus.action", ["frame": 3]))
        #expect(line.events.last == .action(["frame": 2]), "both are the app's picture 2")
    }

    @Test func aNewerPictureIsBetterThanTheRestOfAnOldOne() {
        let line = Line(perSecond: 10, takesAreas: true)
        line.show(1)
        line.clock.advance(by: 100)
        line.encoder.partial = 1
        line.show(2, isFull: false)
        line.show(3, isFull: false)
        line.clock.advance(by: 1000)
        #expect(line.shown == ["full 1", "+2", "+3"])
    }
}
