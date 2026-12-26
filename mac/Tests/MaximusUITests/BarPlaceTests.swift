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
        model.useThisComputer(false)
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
