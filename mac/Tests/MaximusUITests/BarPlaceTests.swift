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

    private func typed(_ link: Snapshots.NoLink) -> [String] { link.sent.filter { $0.track == "maximus.typed" }.compactMap { $0.payload["text"]?.string } }

    @Test func continueSendsAFollowUpThatGoesOnFromHere() throws {
        let (model, link, _) = Snapshots.pretendServer()
        model.session.submit("Open the garden page")
        Snapshots.fail(link)
        #expect(model.notFinished?.offers == [.goOn, .showMe, .again])
        model.fieldText = "Something else"
        model.take(.goOn)
        #expect(model.fieldText == "Something else" && model.session.unfinished == nil, "what the person is writing stays")
        let sent = try #require(typed(link).last)
        #expect(sent.contains("Open the garden page") && sent == NextTry.goOn.request(for: "Open the garden page"))
        // If that fails too, the bar still names what the person asked for, and the next try does not grow.
        Snapshots.fail(link, ask: 2)
        #expect(model.session.unfinished == sent && model.notFinished?.asked == "Open the garden page")
        model.take(.showMe)
        #expect(typed(link).last == NextTry.showMe.request(for: "Open the garden page"))
    }

    @Test func tryAgainSendsTheSameRequestAfresh() throws {
        let (model, link, _) = Snapshots.pretendServer()
        model.session.submit("Open the garden page")
        Snapshots.fail(link)
        model.fieldText = "Something else"
        model.take(.again)
        #expect(typed(link) == ["Open the garden page", "Open the garden page"] && model.session.unfinished == nil)
        #expect(model.fieldText == "Something else", "what the person is writing stays")
        Snapshots.fail(link, ask: 2)
        #expect(model.notFinished?.asked == "Open the garden page")
    }

    /// The bar still names the first request, and no try asks for a step that an earlier one did.
    @Test func tryAgainNeverAsksForADoneStep() throws {
        let (model, link, _) = Snapshots.pretendServer()
        let asked = "Mark the title and make it blue", done = "Done already: left a note."
        model.session.submit(asked)
        Snapshots.noteAndGiveUp(link)
        model.take(.again)
        let sent = try #require(typed(link).last)
        #expect(sent.hasPrefix("Do only what is left of this request: \(asked). \(done)"))
        // The next try does nothing at all.
        Snapshots.fail(link, ask: 2, saying: nil)
        #expect(model.notFinished?.asked == asked)
        model.take(.again)
        #expect(typed(link).last?.contains(done) == true && typed(link).last?.components(separatedBy: asked).count == 2)
        Snapshots.fail(link, ask: 3, saying: nil)
        // Without a way to the server, the same words wait in the field, and what is known stays known.
        model.pauseScreen(true)
        model.take(.again)
        #expect(model.fieldText.contains(done))
        model.pauseScreen(false)
        model.submitField()
        Snapshots.fail(link, ask: 4, saying: nil)
        #expect(model.notFinished?.asked == asked)
        // Something else has nothing to do with it.
        model.session.submit("Open the garden page")
        Snapshots.fail(link, ask: 5)
        model.take(.again)
        #expect(typed(link).last == "Open the garden page")
    }

    /// Nothing would reach the server, so the person gets the words back and sends them when it can work.
    @Test func withoutAServerTryAgainPutsTheWordsBack() {
        let (model, link, _) = Snapshots.pretendServer()
        model.session.submit("Open the garden page")
        Snapshots.fail(link)
        model.pauseScreen(true)
        let before = typed(link).count
        model.take(.again)
        #expect(model.fieldText == "Open the garden page" && typed(link).count == before && model.session.unfinished == nil)
    }

    /// The server said nothing, and the bar still says what was done, and tells the server where it stopped.
    @Test func withoutAWordOfTheServerTheStepsSayWhatHappened() throws {
        let model = Snapshots.stuckAfterAStep()
        let unfinished = try #require(model.notFinished)
        #expect(unfinished.message == "I left a note, but could not click “Title”, because the request had changed meanwhile")
        #expect(unfinished.offers == [.goOn, .showMe, .again])
        #expect(NextTry.showMe.request(for: unfinished.asked, after: model.session.trail)?.hasSuffix("It stopped at: click “Title”.") == true)
    }

    @Test func showMeWhereAsksForGuidanceOnly() throws {
        let (model, link, _) = Snapshots.pretendServer()
        model.session.submit("Open the garden page")
        Snapshots.fail(link)
        model.take(.showMe)
        let sent = try #require(typed(link).last)
        #expect(sent.hasPrefix("Show me where") && sent.contains("do not click or type") && model.session.unfinished == nil)
    }

    @Test func onlyWhatCanWorkIsOffered() {
        let (model, link, _) = Snapshots.pretendServer()
        model.session.submit("Open the garden page")
        Snapshots.fail(link, saying: nil)
        #expect(model.notFinished?.offers == [.showMe, .again], "the server never said how far it came")
        model.pauseScreen(true)
        #expect(model.notFinished?.offers == [.again], "no picture would leave")
        let before = typed(link).count
        model.take(.showMe)
        #expect(typed(link).count == before && model.session.unfinished != nil, "what is not offered does nothing")
        model.pauseScreen(false)
        link.onEvent?(.link(.tryingAgain("The server does not answer")))
        #expect(model.notFinished.map { $0.offers == [.again] } ?? true, "nothing would reach the server")
    }
}
