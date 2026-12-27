import ApplicationServices
import MaximusKit
import SwiftUI
import Testing

@testable import MaximusSystem
@testable import MaximusUI

/// What a mark does when things around it change.
@MainActor @Suite(.serialized) struct MarkTests {
    private static func button(_ name: String?, _ x: Double, _ y: Double, _ width: Double = 80, _ height: Double = 30) -> FakeNode {
        MadeUpScreen.part("AXButton", CGRect(x: x, y: y, width: width, height: height), name: name)
    }
    private func window(_ parts: [FakeNode], _ frame: CGRect = CGRect(x: 100, y: 100, width: 600, height: 500), bundle: String = "com.example.app") -> MadeUpScreen {
        let made = MadeUpScreen()
        made.window(10, frame, parts, bundle: bundle)
        return made
    }
    private static func isAt(_ mark: Drawing?, _ x: Double, _ y: Double, _ width: Double = 80, _ height: Double = 30) -> Bool {
        mark?.frame == ScreenFrame(x: x, y: y, width: width, height: height)
    }

    // MARK: Which control

    @Test func theMarkTakesTheFrameOfTheControlWithTheName() async {
        let rig = MarkRig(window([Self.button("Save", 200, 200), Self.button("Send", 300, 200)]))
        // The model is a whole button off.
        rig.point(330, 215, "Save")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200) })
    }

    @Test(arguments: ["save", "Save.", "Save button", "Click the button \"Save\"", "Here: “Save”"]) func theNameCanBeWrittenInManyWays(_ words: String) async {
        let rig = MarkRig(window([Self.button("Save", 200, 200), Self.button("Send", 300, 200)]))
        rig.point(250, 240, words)
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200) })
    }

    @Test func theNearerOneOfTwoWithTheSameNameCounts() async {
        let rig = MarkRig(window([Self.button("Delete", 200, 200), Self.button("Delete", 200, 300), Self.button("Delete", 200, 400)]))
        rig.point(300, 310, "Delete")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 300) })
    }

    @Test func theMarkNeverJumpsToAnotherName() async {
        let rig = MarkRig(window([Self.button("Send", 300, 200)]))
        rig.point(310, 210, "Save")
        #expect(await rig.wait { rig.mark?.place != nil })
        #expect(rig.mark?.place == .spot(moved: ScreenPoint(x: 0, y: 0)))
    }

    @Test func farAwayCountsOnlyIfNothingElseHasThatName() async {
        let one = MarkRig(window([Self.button("Save", 110, 110), Self.button("Save all", 110, 200)]))
        one.point(600, 550, "Save")
        #expect(await one.wait { Self.isAt(one.mark, 110, 110) })
        let two = MarkRig(window([Self.button("Save", 110, 110), Self.button("Save", 110, 200)]))
        two.point(600, 550, "Save")
        #expect(await two.wait { two.mark?.place != nil })
        #expect(two.mark?.frame == nil)
    }

    /// The app does not say that there is "Clear", and "Clear all" does something else.
    @Test func aPartOfANameIsNoName() async {
        let rig = MarkRig(window([Self.button("Clear all", 300, 200)]))
        rig.point(240, 215, "Clear", id: "a")
        #expect(await rig.wait { rig.mark?.place != nil })
        #expect(rig.mark?.frame == nil)
        rig.session.clearDrawings()
        rig.point(310, 215, "Clear", id: "b")
        #expect(await rig.wait { rig.mark?.place != nil })
        #expect(rig.mark?.frame == nil)
    }

    @Test func aNamelessControlCountsOnlyRightThere() async {
        let rig = MarkRig(window([Self.button(nil, 200, 200)]))
        rig.point(210, 210, "The pencil", id: "a")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200) })
        rig.session.clearDrawings()
        rig.point(300, 210, "The pencil", id: "b")
        #expect(await rig.wait { rig.mark?.place != nil })
        #expect(rig.mark?.frame == nil)
    }

    @Test func wordsInARowMeanTheRow() async {
        let words = MadeUpScreen.part("AXStaticText", CGRect(x: 210, y: 205, width: 60, height: 20), [], [kAXValueAttribute: "Holiday"])
        let row = MadeUpScreen.part("AXRow", CGRect(x: 200, y: 200, width: 300, height: 30), [words])
        let rig = MarkRig(window([row]))
        rig.point(240, 260, "Holiday")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200, 300, 30) })
    }

    /// What somebody typed could be anything, so it never names the field. The words themselves can be meant.
    @Test func whatAFieldHoldsIsNeverItsName() async {
        let field = MadeUpScreen.part("AXTextField", CGRect(x: 200, y: 200, width: 200, height: 30), name: "Subject", [kAXValueAttribute: "Secret plan"])
        let rig = MarkRig(window([field]))
        rig.point(210, 260, "plan", id: "a")
        #expect(await rig.wait { Self.isAt(rig.mark, 256, 200, 32, 20) })
        rig.session.clearDrawings()
        rig.point(210, 260, "Subject", id: "b")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200, 200, 30) })
    }

    /// In a page, the typed words are a part of their own inside the field.
    @Test func wordsInsideAFieldAreNeverItsName() async {
        let typed = MadeUpScreen.part("AXStaticText", CGRect(x: 205, y: 205, width: 100, height: 20), [], [kAXValueAttribute: "Secret plan"])
        let field = MadeUpScreen.part("AXTextArea", CGRect(x: 200, y: 200, width: 300, height: 100), [typed], name: "Message")
        let rig = MarkRig(window([field]))
        rig.point(210, 210, "Secret plan")
        #expect(await rig.wait { rig.mark?.place != nil })
        #expect(rig.mark?.frame == nil)
    }

    @Test func aMarkGoesWhenItsAppIsHidden() async {
        let rig = MarkRig(window([Self.button("Save", 200, 200)], bundle: "com.example.secret"))
        rig.point(210, 210, "Save")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200) })
        rig.hidden.replace(["com.example.secret"])
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    /// The person sees that window, and the picture did not show it.
    @Test func whatLiesBehindAHiddenAppIsNotMarkedOnTopOfIt() async {
        let made = MadeUpScreen()
        made.window(11, CGRect(x: 0, y: 0, width: 800, height: 800), [], bundle: "com.example.secret")
        made.window(10, CGRect(x: 100, y: 100, width: 600, height: 500), [Self.button("Save", 200, 200)])
        let rig = MarkRig(made, hides: ["com.example.secret"])
        rig.point(210, 210, "Save")
        #expect(await rig.wait { rig.mark?.isVisible == false })
    }

    @Test func aHiddenAppIsNotRead() async {
        let rig = MarkRig(window([Self.button("Save", 200, 200)], bundle: "com.example.secret"), hides: ["com.example.secret"])
        rig.point(210, 210, "Save")
        #expect(await rig.wait { rig.mark?.place != nil })
        #expect(rig.mark?.frame == nil)
    }

    @Test func maximusOwnBarIsNeverMeant() async {
        let made = MadeUpScreen()
        made.window(MadeUpScreen.own, CGRect(x: 150, y: 150, width: 300, height: 100), [Self.button("Save", 210, 205)], bundle: "own", layer: 26)
        made.window(10, CGRect(x: 100, y: 100, width: 600, height: 500), [Self.button("Save", 200, 200)])
        let rig = MarkRig(made)
        rig.point(220, 215, "Save")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200) })
        #expect(rig.aims.contains(ScreenPoint(x: 240, y: 215)), "the bar makes way")
        rig.session.clearDrawings()
        #expect(rig.aims.isEmpty)
    }

    @Test func theMenuBarAndTheDockCanBeMarked() async {
        let made = window([])
        made.panes = []
        made.menuBar(10, ["File", "View"])
        made.dock(["Mail", "Notes"])
        made.window(10, CGRect(x: 0, y: 30, width: 1000, height: 900), [])
        let rig = MarkRig(made)
        rig.point(100, 45, "View", id: "a")
        #expect(await rig.wait { Self.isAt(rig.mark, 90, 0, 70, 30) })
        rig.session.clearDrawings()
        rig.point(350, 960, "Notes", id: "b")
        #expect(await rig.wait { Self.isAt(rig.mark, 360, 940, 60, 60) })
    }

    /// The display need not begin at 0, 0, and need not be a square.
    @Test func anotherPlaceAndSizeOfTheDisplay() async {
        let area = CGRect(x: 1440, y: -200, width: 1920, height: 1080)
        let made = window([Self.button("Save", 1632, 16, 192, 54)], CGRect(x: 1440, y: -200, width: 1920, height: 1080))
        let rig = MarkRig(made, area: area)
        rig.point(140, 210, "Save")
        #expect(await rig.wait { Self.isAt(rig.mark, 100, 200, 100, 50) })
    }

    /// Only the main display is in the pictures.
    @Test func aMarkForAnotherDisplayIsNotDrawnOnThisOne() {
        let rig = MarkRig(window([]))
        rig.act("a", ["kind": "point", "x": 500, "y": 500, "text": "Save"], display: 2)
        #expect(rig.session.drawings.isEmpty)
    }

    // MARK: Following

    private func marked(_ parts: [FakeNode], _ made: MadeUpScreen? = nil) async -> MarkRig {
        let rig = MarkRig(made ?? window(parts))
        rig.point(210, 210, "Save")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200) })
        return rig
    }

    @Test func theMarkMovesWithItsWindow() async {
        let save = Self.button("Save", 200, 200)
        let rig = await marked([save])
        rig.change { save.values[kAXPositionAttribute] = CGPoint(x: 260, y: 240) }
        let old = rig.made.panes[0]
        rig.change { rig.made.panes[0] = Pane(number: old.number, process: old.process, bundle: old.bundle, frame: old.frame.offsetBy(dx: 60, dy: 40), layer: old.layer) }
        #expect(await rig.wait { Self.isAt(rig.mark, 260, 240) })
    }

    /// Found around the estimate, and not right at it.
    @Test func aMarkFromBesideItsControlMovesAlongToo() async {
        let save = Self.button("Save", 200, 200), rig = MarkRig(window([save, Self.button("Send", 300, 200)]))
        rig.point(330, 215, "Save")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200) })
        rig.change { save.values[kAXPositionAttribute] = CGPoint(x: 260, y: 300) }
        #expect(await rig.wait { Self.isAt(rig.mark, 260, 300) })
        rig.change { save.values[kAXTitleAttribute] = "Delete all" }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    @Test func theMarkHidesWhenItsControlIsScrolledAwayAndComesBack() async {
        let save = Self.button("Save", 200, 200)
        let list = MadeUpScreen.part("AXScrollArea", CGRect(x: 150, y: 150, width: 400, height: 300), [save])
        let rig = await marked([list]), steps = rig.steps
        rig.change { save.values[kAXPositionAttribute] = CGPoint(x: 200, y: 20) }
        #expect(await rig.wait { rig.mark?.isVisible == false })
        #expect(rig.aims.isEmpty)
        rig.change { save.values[kAXPositionAttribute] = CGPoint(x: 200, y: 300) }
        #expect(await rig.wait { rig.mark?.isVisible == true && Self.isAt(rig.mark, 200, 300) })
        #expect(rig.aims.contains(ScreenPoint(x: 240, y: 315)) && rig.steps == steps, "the bar hears of it, and not as of a step")
    }

    @Test func theMarkHidesUnderAnotherWindow() async {
        let rig = await marked([Self.button("Save", 200, 200)])
        let old = rig.made.panes
        rig.change { rig.made.panes = [Pane(number: 90, process: 11, bundle: "com.example.other", frame: CGRect(x: 0, y: 0, width: 900, height: 900), layer: 0)] + old }
        #expect(await rig.wait { rig.mark?.isVisible == false })
        rig.change { rig.made.panes = old }
        #expect(await rig.wait { rig.mark?.isVisible == true })
    }

    @Test func theMarkGoesWithAControlThatIsGone() async {
        let save = Self.button("Save", 200, 200)
        let rig = await marked([save])
        rig.change { save.silent = [kAXPositionAttribute] }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    @Test func theMarkGoesWhenThePartBecomesSomethingElse() async {
        let save = Self.button("Save", 200, 200)
        let rig = await marked([save])
        rig.change { save.values[kAXTitleAttribute] = "Delete all" }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    /// A list gives its rows new words when it scrolls.
    @Test func theMarkGoesWhenTheRowShowsSomethingElse() async {
        let words = MadeUpScreen.part("AXStaticText", CGRect(x: 210, y: 205, width: 60, height: 20), [], [kAXValueAttribute: "Invoice 12"])
        let row = MadeUpScreen.part("AXRow", CGRect(x: 200, y: 200, width: 300, height: 30), [words])
        let rig = MarkRig(window([row]))
        rig.point(300, 210, "Invoice 12")
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200, 300, 30) })
        rig.change { words.values[kAXValueAttribute] = "Invoice 12 draft" }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    @Test func theMarkGoesWhenItsRowHasNoNameAnyMore() async {
        let save = Self.button("Save", 200, 200)
        let rig = await marked([save])
        rig.change { save.values[kAXTitleAttribute] = nil }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    /// A line around the whole of it would lie on the other window.
    @Test func theLineGoesAroundThePartThatShows() async {
        let rig = await marked([Self.button("Save", 200, 200)])
        let old = rig.made.panes
        rig.change { rig.made.panes = [Pane(number: 90, process: 11, bundle: "com.example.other", frame: CGRect(x: 230, y: 0, width: 600, height: 900), layer: 0)] + old }
        #expect(await rig.wait { Self.isAt(rig.mark, 200, 200, 30, 30) })
    }

    @Test func aClosedWindowTakesItsMarkAlongAtOnce() async {
        let save = Self.button("Save", 200, 200)
        let rig = await marked([save])
        rig.change { save.silent = [kAXPositionAttribute] }
        rig.change { rig.made.panes = [] }
        #expect(await rig.wait { rig.mark?.isVisible != true })
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    @Test func maximusOwnSettingsCoverAMark() async {
        let rig = await marked([Self.button("Save", 200, 200)])
        rig.change { rig.made.panes.insert(Pane(number: 91, process: MadeUpScreen.own, bundle: "own", frame: CGRect(x: 0, y: 0, width: 900, height: 900), layer: 0), at: 0) }
        #expect(await rig.wait { rig.mark?.isVisible == false })
    }

    @Test func anEstimateMovesWithWhatLiesThere() async {
        let picture = MadeUpScreen.part("AXImage", CGRect(x: 200, y: 200, width: 200, height: 200))
        let rig = MarkRig(window([picture]))
        rig.point(300, 300, "The red roof")
        #expect(await rig.wait { rig.mark?.place != nil })
        rig.change { picture.values[kAXPositionAttribute] = CGPoint(x: 230, y: 260) }
        #expect(await rig.wait { rig.mark?.moved == ScreenPoint(x: 30, y: 60) })
    }

    // MARK: Taking them away

    @Test func theNextRequestTakesTheMarksAway() async {
        let rig = await marked([Self.button("Save", 200, 200)])
        rig.session.submit("And now something else")
        #expect(rig.session.drawings.isEmpty)
    }

    /// A spoken one begins with the server's word for it.
    @Test func aSpokenRequestTakesThemAwayToo() async {
        let rig = await marked([Self.button("Save", 200, 200)])
        rig.task(ask: 1, state: "done")
        #expect(rig.session.drawings.count == 1, "the end of a request leaves what it showed")
        rig.task(ask: 2)
        #expect(rig.session.drawings.isEmpty)
    }

    @Test func stopAndEscapeTakeTheMarksAway() async {
        for end in [Session.stop, Session.escape] {
            let rig = await marked([Self.button("Save", 200, 200)])
            end(rig.session)()
            #expect(rig.session.drawings.isEmpty)
        }
    }

    @Test func marksGoWithTheConnection() async {
        let rig = await marked([Self.button("Save", 200, 200)])
        rig.link.onEvent?(.connection(up: false))
        #expect(rig.session.drawings.isEmpty)
    }

    // MARK: Where no app says what is there

    private func guessed(longestGuess: TimeInterval = MarkFinder.longestGuess, kind: String = "point") async -> MarkRig {
        let made = MadeUpScreen()
        made.pane(10, CGRect(x: 100, y: 100, width: 600, height: 500))
        let rig = MarkRig(made, longestGuess: longestGuess)
        rig.point(300, 300, "The red roof", kind: kind)
        #expect(await rig.wait { rig.mark?.place != nil })
        return rig
    }

    @Test(arguments: ["moved", "larger", "closed", "covered"]) func aGuessGoesWhenItsWindowChanges(_ how: String) async throws {
        let rig = await guessed()
        try await Task.sleep(for: .milliseconds(600))
        #expect(rig.session.drawings.count == 1, "it stays while nothing changes")
        let old = rig.made.panes[0]
        rig.change {
            switch how {
            case "moved": rig.made.panes = [Pane(number: old.number, process: old.process, bundle: old.bundle, frame: old.frame.offsetBy(dx: 40, dy: 0), layer: 0)]
            case "larger": rig.made.panes = [Pane(number: old.number, process: old.process, bundle: old.bundle, frame: old.frame.insetBy(dx: -20, dy: 0), layer: 0)]
            case "closed": rig.made.panes = []
            default: rig.made.panes = [Pane(number: 90, process: 11, bundle: "com.example.other", frame: old.frame, layer: 0), old]
            }
        }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    /// The window can show something else, and nobody says so.
    @Test func aGuessEndsAfterAWhile() async {
        let rig = await guessed(longestGuess: 0.2)
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    /// It says something of its own, and the person may still be reading it.
    @Test func aNoteStaysUntilItsWindowChanges() async throws {
        let made = window([MadeUpScreen.part("AXScrollArea", CGRect(x: 100, y: 100, width: 600, height: 500))])
        let page = MarkRig(made, longestGuess: 0.2)
        page.point(300, 300, "Nothing is due this week.", kind: "note")
        for rig in [await guessed(longestGuess: 0.2, kind: "note"), page] {
            #expect(await rig.wait { rig.mark?.place != nil })
            try await Task.sleep(for: .milliseconds(900))
            #expect(rig.session.drawings.count == 1)
            rig.change { rig.made.panes = [] }
            #expect(await rig.wait { rig.mark?.isVisible != true })
        }
    }

    @Test func anAnswerForARemovedMarkBringsNothingBack() async throws {
        let rig = MarkRig(window([Self.button("Save", 200, 200)]))
        rig.point(210, 210, "Save")
        rig.session.clearDrawings()
        try await Task.sleep(for: .milliseconds(250))
        #expect(rig.session.drawings.isEmpty)
    }

    // MARK: The bar and the screen

    @Test func theBarSaysWhatIsMarked() async {
        let rig = MarkRig(window([Self.button("View", 200, 200), Self.button("Appearance", 200, 300)]))
        rig.point(210, 210, "View", id: "a")
        rig.point(210, 310, "Appearance", id: "b")
        #expect(await rig.wait { rig.session.reply == "Here: View, then Appearance." })
        rig.link.onEvent?(.say(["v": 1, "epoch": 1, "task": "t", "text": "It is in the View menu."]))
        rig.task(state: "done")
        #expect(rig.session.reply == "It is in the View menu.")
        rig.session.remove(drawing: "b")
        #expect(rig.session.reply == "It is in the View menu.", "the words of the server count more")
    }

    @Test func aLongTextIsNotReadOutAsAName() async {
        let rig = MarkRig(window([Self.button("Save", 200, 200)]))
        rig.point(210, 210, "Press \"Save\" here once you have written everything that you wanted to write")
        #expect(await rig.wait { rig.session.reply == "Here: Save." })
    }

    /// The line has a light and a dark edge, so one of the three stands out on everything.
    @Test(arguments: [Color.white, .black, .gray, Color(red: 0.76, green: 0.094, blue: 0.357)]) func theMarkShowsOnEveryBackground(_ background: Color) async throws {
        let rig = await marked([Self.button("Save", 200, 200)])
        let picture = try rig.picture(CGSize(width: 1000, height: 1000), scale: 2, background: background)
        // Across the left side of the ring.
        let row = (170..<200).flatMap { x in [x * 2, x * 2 + 1] }.compactMap { picture.pixel($0, 430) }
        let light = row.map { Double($0.red) * 0.2126 + Double($0.green) * 0.7152 + Double($0.blue) * 0.0722 }
        #expect(try #require(light.max()) - #require(light.min()) > 110)
    }
}
