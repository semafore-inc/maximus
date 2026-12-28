import CoreGraphics
import Testing

@testable import MaximusKit

/// Made-up displays. Nothing asks the system which ones there are.
struct DisplaysTests {
    /// A laptop with a larger display to its right and a small one above it.
    private let desk = DisplayList(
        [
            .init(id: 7, bounds: CGRect(x: 1440, y: -180, width: 2560, height: 1440)),
            .init(id: 3, bounds: CGRect(x: 0, y: 0, width: 1440, height: 900)),
            .init(id: 9, bounds: CGRect(x: 200, y: -600, width: 800, height: 600)),
        ], main: 3)

    @Test func theMainDisplayIsNumberOneAndTheOthersFollowFromLeftToRight() {
        #expect(desk.all.map(\.id) == [3, 9, 7])
        #expect(desk.bounds(1) == CGRect(x: 0, y: 0, width: 1440, height: 900))
        #expect(desk.bounds(3) == CGRect(x: 1440, y: -180, width: 2560, height: 1440))
        #expect(desk.number(of: 7) == 3 && desk.id(2) == 9)
    }

    @Test func aDisplayThatIsNotThereHasNoPlace() {
        #expect(desk.bounds(0) == nil && desk.bounds(4) == nil && desk.bounds(-1) == nil)
        #expect(desk.number(of: 1) == nil && desk.id(4) == nil)
        #expect(DisplayList([], main: 1).bounds(1) == nil)
    }

    @Test func withoutAKnownMainDisplayTheFirstFromTheLeftIsNumberOne() {
        let list = DisplayList([.init(id: 5, bounds: CGRect(x: 100, y: 0, width: 10, height: 10)), .init(id: 6, bounds: CGRect(x: 0, y: 0, width: 100, height: 10))], main: 99)
        #expect(list.all.map(\.id) == [6, 5])
    }

    @Test func aPointBelongsToTheDisplayThatHoldsIt() {
        #expect(desk.number(at: CGPoint(x: 10, y: 10)) == 1)
        #expect(desk.number(at: CGPoint(x: 1440, y: 10)) == 3, "the edge belongs to the display that begins there")
        #expect(desk.number(at: CGPoint(x: 300, y: -1)) == 2)
        #expect(desk.number(at: CGPoint(x: -5, y: 10)) == nil)
    }

    @Test func aWindowBelongsToTheDisplayThatShowsMostOfIt() {
        #expect(desk.number(holding: CGRect(x: 1000, y: 100, width: 600, height: 400)) == 1)
        #expect(desk.number(holding: CGRect(x: 1300, y: 100, width: 600, height: 400)) == 3)
        #expect(desk.number(holding: CGRect(x: -900, y: 0, width: 100, height: 100)) == nil)
        #expect(desk.number(holding: .null) == nil)
    }

    @Test func aPartOfADisplayIsNamedInThousandthsOfIt() {
        let part = desk.part(CGRect(x: 1440 + 256, y: -180 + 144, width: 512, height: 720), of: 3)
        #expect(part == ScreenPart(x: 100, y: 100, width: 200, height: 500))
        #expect(desk.part(CGRect(x: -144, y: -90, width: 288, height: 180), of: 1) == ScreenPart(x: 0, y: 0, width: 100, height: 100))
        #expect(desk.part(CGRect(x: 5000, y: 0, width: 10, height: 10), of: 1) == nil)
    }

    // MARK: Which display to show

    @Test func itBeginsWithTheMainDisplay() {
        var follow = DisplayFollow()
        #expect(follow.choice(at: 0, count: 3) == 1)
    }

    @Test func theWindowInFrontIsFollowedAtOnce() {
        var follow = DisplayFollow()
        follow.front(on: 2, at: 1000)
        #expect(follow.choice(at: 1000, count: 2) == 2)
    }

    @Test func aPointerThatOnlyPassesChangesNothingAndOneThatRestsDoes() {
        var follow = DisplayFollow()
        follow.front(on: 1, at: 0)
        follow.pointer(on: 2, at: 1000)
        #expect(follow.choice(at: 1000 + DisplayFollow.restMs - 1, count: 2) == 1)
        #expect(follow.choice(at: 1000 + DisplayFollow.restMs, count: 2) == 2)
        follow.pointer(on: 2, at: 5000)
        #expect(follow.choice(at: 5000, count: 2) == 2, "it has been there all the time")
    }

    @Test func whatHappenedLastCounts() {
        var follow = DisplayFollow()
        follow.pointer(on: 2, at: 0)
        follow.front(on: 1, at: 2000)
        #expect(follow.choice(at: 2000, count: 2) == 1)
        follow.pointer(on: 2, at: 2100)
        follow.pointer(on: 1, at: 2200)
        follow.pointer(on: 2, at: 2300)
        #expect(follow.choice(at: 2300 + DisplayFollow.restMs, count: 2) == 2)
    }

    @Test func aPointerOverNothingKnownLeavesTheChoiceAlone() {
        var follow = DisplayFollow()
        follow.front(on: 2, at: 0)
        follow.pointer(on: nil, at: 100)
        follow.front(on: nil, at: 200)
        #expect(follow.choice(at: 5000, count: 2) == 2)
    }

    @Test func aStepNamesItsDisplayAndThatHoldsWhileItsResultIsLookedAt() {
        var follow = DisplayFollow()
        follow.front(on: 1, at: 0)
        follow.step(on: 2, at: 1000)
        #expect(follow.choice(at: 1000, count: 2) == 2)
        follow.pointer(on: 1, at: 1100)
        follow.front(on: 1, at: 1200)
        #expect(follow.choice(at: 1000 + DisplayFollow.stepMs - 1, count: 2) == 2)
        #expect(follow.choice(at: 1000 + DisplayFollow.stepMs, count: 2) == 1)
    }

    @Test func aDisplayThatWasUnpluggedIsNotChosen() {
        var follow = DisplayFollow()
        follow.front(on: 3, at: 0)
        #expect(follow.choice(at: 0, count: 3) == 3)
        #expect(follow.choice(at: 0, count: 2) == 1)
        follow.step(on: 0, at: 10)
        #expect(follow.choice(at: 10, count: 2) == 1)
    }
}
