import AppKit
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusUI

/// The bar must not lie over the control that Maximus is about to press: what is read there would be the bar.
@MainActor struct BarPlaceTests {
    private let area = NSRect(x: 0, y: 0, width: 1440, height: 870)
    private let size = NSSize(width: 420, height: 110)

    private func place(_ points: [NSPoint], home: BarCorner = .centre, now: BarSpot? = nil, size: NSSize? = nil) -> BarSpot {
        BarSpot.choose(home: home, now: now, size: size ?? self.size, in: area, clearOf: points)
    }

    @Test func itStaysWhereThePersonPutItIfNothingIsBelow() {
        for home in BarCorner.allCases {
            #expect(place([], home: home) == BarSpot(corner: home))
            #expect(place([NSPoint(x: 720, y: 300)], home: home) == BarSpot(corner: home))
        }
    }

    @Test func itLeavesTheControlAndWhatOpensBelowIt() {
        let field = NSPoint(x: 700, y: 840)
        let spot = place([field])
        #expect(spot.corner != .centre)
        #expect(!spot.frame(of: size, in: area).insetBy(dx: -BarSpot.margin, dy: -BarSpot.margin).contains(field))
        #expect(place([NSPoint(x: 60, y: 840)], home: .left).corner == .right, "as far away as it can")
    }

    /// It would hop to and fro between two steps.
    @Test func itStaysAwayWhileThatPlaceIsFree() {
        let away = BarSpot(corner: .right)
        #expect(place([NSPoint(x: 720, y: 300)], now: away) == away)
        #expect(place([NSPoint(x: 1400, y: 840)], now: away) == BarSpot(corner: .centre))
        #expect(place([], now: away) == BarSpot(corner: .centre), "the work is over")
    }

    /// At the largest text, two places at the top can cover the same point, and a drag has two.
    @Test func ifTheTopIsTakenItGoesToTheBottom() {
        let wide = NSSize(width: 700, height: 400)
        let spot = place([NSPoint(x: 300, y: 800), NSPoint(x: 1000, y: 800)], size: wide)
        #expect(spot.isAtBottom)
        let frame = spot.frame(of: wide, in: area)
        #expect(area.contains(frame) && !frame.contains(NSPoint(x: 300, y: 800)) && !frame.contains(NSPoint(x: 1000, y: 800)))
    }

    @Test func withoutAnyFreePlaceItStays() {
        #expect(place([NSPoint(x: 720, y: 435)], size: NSSize(width: 1400, height: 860)) == BarSpot(corner: .centre))
    }

    /// The first point is the one of the step. A covered mark is a pity, and a covered control stops the step.
    @Test func ifMarksAreEverywhereItStillLeavesTheControl() {
        let step = NSPoint(x: 720, y: 840)
        let marks = [200, 720, 1240].flatMap { x in [NSPoint(x: x, y: 830), NSPoint(x: x, y: 40)] }
        for home in BarCorner.allCases {
            let spot = place([step] + marks, home: home)
            #expect(!spot.frame(of: size, in: area).insetBy(dx: -BarSpot.margin, dy: -BarSpot.margin).contains(step))
        }
        #expect(place([step, NSPoint(x: 100, y: 830)] + marks).corner == .right, "as many of the marks as it can")
    }

    // MARK: A field that Maximus types into

    private func covers(_ spot: BarSpot, _ field: NSRect, in area: NSRect) -> Bool { spot.frame(of: size, in: area).intersects(field) }

    @Test func itLeavesAFieldAtAnyEdge() {
        let fields = [
            "top": NSRect(x: 500, y: 830, width: 400, height: 30), "right": NSRect(x: 1100, y: 820, width: 340, height: 40),
            "bottom": NSRect(x: 400, y: 5, width: 600, height: 40), "wide": NSRect(x: 0, y: 830, width: 1440, height: 30),
        ]
        for (name, field) in fields {
            for home in BarCorner.allCases {
                for now in [nil, BarSpot(corner: .centre, isAtBottom: true), BarSpot(corner: .right)] {
                    let spot = BarSpot.choose(home: home, now: now, size: size, in: area, clearOf: [], field: field)
                    #expect(!covers(spot, field, in: area), "\(name), from \(home)")
                }
            }
        }
        #expect(BarSpot.choose(home: .left, now: nil, size: size, in: area, clearOf: [], field: fields["right"]) == BarSpot(corner: .left), "not in the way")
    }

    @Test func marksDecideOnlyBetweenPlacesThatLeaveTheFieldFree() {
        let field = NSRect(x: 500, y: 830, width: 400, height: 30), right = NSPoint(x: 1300, y: 840), left = NSPoint(x: 100, y: 840)
        func spot(_ marks: [NSPoint]) -> BarSpot { BarSpot.choose(home: .centre, now: BarSpot(corner: .right), size: size, in: area, clearOf: marks, field: field) }
        #expect(spot([]) == BarSpot(corner: .right) && spot([right]) == BarSpot(corner: .left))
        let everywhere = [left, right] + [100, 720, 1300].map { NSPoint(x: $0, y: 40) }
        #expect(spot(everywhere) == BarSpot(corner: .right), "every other place is marked, too")
    }

    @Test func ofALargeFieldItCoversAsLittleAsItCan() {
        let page = NSRect(x: 0, y: 0, width: 1000, height: 870)
        #expect(BarSpot.choose(home: .left, now: nil, size: size, in: area, clearOf: [], field: page) == BarSpot(corner: .right))
        #expect(BarSpot.choose(home: .left, now: nil, size: size, in: area, clearOf: [], field: area) == BarSpot(corner: .left), "nothing is better")
    }

    /// One to the left of the main display and higher up, as macOS counts it for Accessibility and for windows.
    @Test func aFieldOnASecondDisplayCounts() {
        let main = NSRect(x: 0, y: 0, width: 1440, height: 900), second = NSRect(x: -1920, y: 300, width: 1920, height: 1080)
        let field = BarSpot.turned(CGRect(x: -1200, y: -470, width: 500, height: 30), under: main)
        #expect(field == NSRect(x: -1200, y: 1340, width: 500, height: 30))
        let bar = { (area: NSRect) in BarSpot.choose(home: .centre, now: nil, size: self.size, in: area, clearOf: [], field: field) }
        #expect(covers(BarSpot(corner: .centre), field, in: second) && !covers(bar(second), field, in: second))
        #expect(bar(main) == BarSpot(corner: .centre), "a bar on the main display stays")
    }

    @Test func theWindowLeavesTheFieldAndComesBackAfterTheWork() throws {
        let (model, _, _) = Snapshots.pretendServer()
        let bar = BarWindow(model: model, isSeen: { _ in true })
        bar.fit()
        bar.settle()
        let screen = try #require(NSScreen.screens.first).frame, home = bar.panel.frame
        let below = NSRect(x: home.midX - 50, y: home.midY - 10, width: 100, height: 20)
        let leave = try #require(model.session.onField), aim = try #require(model.session.onAim)
        leave(BarSpot.turned(below, under: screen))
        #expect(!bar.panel.frame.intersects(below))
        #expect(aim([], 1) && bar.panel.frame == home)
    }

    /// The window is made and moved here, but never put on the screen.
    @Test func theWindowMovesBeforeAStepAndComesBackAfterTheWork() throws {
        let (model, link, _) = Snapshots.pretendServer()
        let bar = BarWindow(model: model, isSeen: { _ in true })
        bar.fit()
        bar.settle()
        let screen = try #require(NSScreen.screens.first).frame
        let home = bar.panel.frame
        func point(_ place: NSPoint) -> ScreenPoint {
            ScreenPoint(x: (place.x - screen.minX) / screen.width * 1000, y: (screen.maxY - place.y) / screen.height * 1000)
        }
        let below = NSPoint(x: home.midX, y: home.midY)
        let aim = try #require(model.session.onAim)
        #expect(aim([point(below)], 1) && !bar.panel.frame.contains(below))
        let away = bar.panel.frame
        #expect(!aim([point(below)], 1) && bar.panel.frame == away)
        // The card of a question makes the bar larger, and it must not grow over the control either.
        bar.panel.setContentSize(NSSize(width: home.width, height: home.height + 200))
        #expect(!bar.panel.frame.contains(below))
        bar.fit()
        #expect(aim([], 1) && bar.panel.frame == home)
        #expect(!aim([point(below)], 2) && bar.panel.frame == home, "another display")
        _ = aim([point(below)], 1)
        model.choose(.notChosen)
        #expect(bar.panel.frame.midX == home.midX, "nothing is left to make way for")
        #expect(!bar.panel.isVisible && link.pictures == 0)
    }

    // MARK: What the bar offers after a failure

    @Test func askAgainPutsTheWordsBackAndSendsNothing() {
        let (model, link, _) = Snapshots.pretendServer()
        model.session.submit("Open the garden page")
        Snapshots.fail(link)
        #expect(model.session.unfinished == "Open the garden page")
        model.fieldText = "Something else"
        model.askAgain()
        #expect(model.fieldText == "Something else" && model.session.unfinished != nil, "what the person is writing stays")
        model.fieldText = ""
        let before = model.fieldRequests
        model.askAgain()
        #expect(model.fieldText == "Open the garden page" && model.fieldRequests == before + 1)
        #expect(model.session.unfinished == nil && !model.session.isBusy, "only the person sends it")
    }
}
