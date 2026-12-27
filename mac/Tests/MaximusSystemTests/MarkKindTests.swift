import ApplicationServices
import MaximusKit
import os
import Testing

@testable import MaximusSystem

/// Marks on things of all kinds: a word in a text, a cell, a whole row, a picture, and what has to be scrolled to first.
@MainActor @Suite(.serialized) struct MarkKindTests {
    private func rig(_ parts: [FakeNode]) -> MarkRig {
        let made = MadeUpScreen()
        made.window(10, CGRect(x: 0, y: 0, width: 1000, height: 1000), parts, isFull: false)
        return MarkRig(made)
    }
    private static func text(_ words: String, _ x: Double, _ y: Double, _ width: Double, _ height: Double = 20, role: String = "AXStaticText", _ more: [String: Any] = [:]) -> FakeNode {
        MadeUpScreen.part(role, CGRect(x: x, y: y, width: width, height: height), [], more.merging([kAXValueAttribute: words]) { $1 })
    }
    private static func frame(_ x: Double, _ y: Double, _ width: Double, _ height: Double) -> ScreenFrame { ScreenFrame(x: x, y: y, width: width, height: height) }
    private func expect(_ rig: MarkRig, _ frame: ScreenFrame?, _ comment: Comment? = nil) async {
        #expect(await rig.wait { rig.mark?.place != nil && rig.mark?.frame == frame }, comment)
    }

    // MARK: A word in a text

    private static let letter = "We meet at the harbour on Friday. The harbour opens early, and the party is after lunch."

    @Test(arguments: ["Friday", "the word \"Friday\"", "Friday.", "FRIDAY"]) func aWordInATextIsMarkedAlone(_ words: String) async {
        let rig = rig([Self.text(Self.letter, 100, 300, 800)])
        rig.point(330, 330, words)
        await expect(rig, Self.frame(100 + 8 * 26, 300, 48, 20))
    }

    @Test func theNearerOfTwoSameWordsCounts() async {
        let rig = rig([Self.text(Self.letter, 100, 300, 800)])
        rig.point(400, 310, "harbour")
        await expect(rig, Self.frame(100 + 8 * 38, 300, 56, 20))
    }

    @Test func aPartOfAWordIsNoWord() async {
        let rig = rig([Self.text(Self.letter, 100, 300, 800)])
        rig.point(600, 310, "art")
        await expect(rig, nil)
    }

    @Test func aWordOfALetterThatSomebodyWrites() async {
        let field = Self.text(Self.letter, 100, 300, 800, 200, role: "AXTextArea")
        field.charactersInLine = 34
        let rig = rig([field])
        rig.point(170, 330, "opens")
        await expect(rig, Self.frame(100 + 8 * 12, 320, 40, 20))
    }

    @Test func theMarkFollowsItsWordWhileTheTextChanges() async {
        let field = Self.text(Self.letter, 100, 300, 800, 200, role: "AXTextArea")
        let rig = rig([field])
        rig.point(330, 310, "Friday")
        await expect(rig, Self.frame(308, 300, 48, 20))
        rig.change { field.values[kAXValueAttribute] = "Hello! " + Self.letter }
        await expect(rig, Self.frame(364, 300, 48, 20))
        rig.change { field.values[kAXValueAttribute] = "Hello!" }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    /// "Friday" is there twice, and a lot is written before both of them at once.
    @Test func theMarkStaysAtItsOwnWord() async {
        let field = Self.text("On Friday we meet, and next Friday we sail.", 20, 300, 960, 200, role: "AXTextArea")
        let rig = rig([field])
        rig.point(60, 310, "Friday")
        await expect(rig, Self.frame(44, 300, 48, 20))
        for _ in 0..<2 {
            let before = field.values[kAXValueAttribute] as? String ?? ""
            rig.change { field.values[kAXValueAttribute] = "This is new and long. " + before }
        }
        await expect(rig, Self.frame(44 + 8 * 44, 300, 48, 20))
        rig.change { field.values[kAXValueAttribute] = (field.values[kAXValueAttribute] as? String ?? "") + " And so on, and so on." }
        try? await Task.sleep(for: .milliseconds(400))
        rig.change { field.values[kAXValueAttribute] = "Once more, this is new. " + (field.values[kAXValueAttribute] as? String ?? "") }
        await expect(rig, Self.frame(44 + 8 * 68, 300, 48, 20))
    }

    @Test func aBusyAppDoesNotLoseTheMark() async throws {
        let field = Self.text(Self.letter, 100, 300, 800, 200, role: "AXTextArea"), rig = rig([field])
        rig.point(330, 310, "Friday")
        await expect(rig, Self.frame(308, 300, 48, 20))
        rig.change { field.silent = [kAXValueAttribute] }
        try await Task.sleep(for: .milliseconds(300))
        #expect(rig.mark?.isVisible == true)
        rig.change { field.silent = ["bounds at all"] }
        try await Task.sleep(for: .milliseconds(200))
        #expect(rig.mark?.isVisible == true)
    }

    /// The name of a button is often a word in some text, too.
    @Test func theOnlyControlWithTheNameCountsMoreThanAWordInAText() async {
        let button = MadeUpScreen.part("AXButton", CGRect(x: 100, y: 100, width: 80, height: 30), name: "Save")
        let rig = rig([button, Self.text("You can save your work as often as you like.", 100, 500, 400)])
        rig.point(180, 560, "Save", id: "a")
        await expect(rig, Self.frame(100, 100, 80, 30))
        rig.session.clearDrawings()
        rig.point(180, 512, "save", id: "b")
        await expect(rig, Self.frame(164, 500, 32, 20), "right at the word, the word is meant")
    }

    @Test func aPasswordIsNeverSearched() async {
        let field = Self.text("apple pie", 100, 300, 300, role: "AXTextField", [kAXSubroleAttribute: "AXSecureTextField"])
        let rig = rig([field])
        rig.point(110, 340, "pie")
        await expect(rig, nil)
    }

    /// The button is meant, and not the word that somebody typed near it.
    @Test func aButtonCountsMoreThanAWordFartherAway() async {
        let button = MadeUpScreen.part("AXButton", CGRect(x: 100, y: 200, width: 80, height: 30), name: "Send")
        let rig = rig([button, Self.text("Please send it", 100, 300, 400, role: "AXTextArea")])
        rig.point(150, 245, "Send")
        await expect(rig, Self.frame(100, 200, 80, 30))
    }

    @Test func withoutThePlaceOfAWordTheEstimateStays() async {
        let words = Self.text(Self.letter, 100, 300, 800)
        words.silent = ["bounds"]
        let rig = rig([words])
        rig.point(330, 310, "Friday")
        await expect(rig, nil)
    }

    // MARK: Cells and rows

    private static func cell(_ words: String, _ x: Double, _ y: Double, role: String = "AXStaticText") -> FakeNode {
        MadeUpScreen.part("AXCell", CGRect(x: x, y: y, width: 150, height: 30), [text(words, x + 4, y + 5, 100, role: role)])
    }
    private static func table(_ rows: [[String]], role: String = "AXStaticText") -> FakeNode {
        MadeUpScreen.part("AXTable", CGRect(x: 100, y: 200, width: 450, height: Double(30 * rows.count)), rows.enumerated().map { index, words in
            let y = 200 + Double(30 * index)
            return MadeUpScreen.part("AXRow", CGRect(x: 100, y: y, width: 450, height: 30), words.enumerated().map { cell($1, 100 + 150 * Double($0), y, role: role) })
        })
    }
    private static let cities = [["City", "Nights", "Price"], ["Oslo", "3", "$420"], ["Lisbon", "5", "$380"], ["Porto", "3", "$310"]]

    @Test(arguments: ["AXStaticText", "AXTextField"]) func aCellIsMarkedAsAWhole(_ role: String) async {
        let rig = rig([Self.table(Self.cities, role: role)])
        rig.point(450, 300, "$380")
        await expect(rig, Self.frame(400, 260, 150, 30))
    }

    @Test func theNearerOfTwoSameCellsCounts() async {
        let rig = rig([Self.table(Self.cities)])
        rig.point(330, 300, "3")
        await expect(rig, Self.frame(250, 290, 150, 30))
    }

    @Test func aWideMarkMeansTheRow() async {
        let rig = rig([Self.table(Self.cities)])
        rig.act("a", ["kind": "highlight", "x": 325, "y": 275, "w": 440, "h": 28, "text": "Lisbon"])
        await expect(rig, Self.frame(100, 260, 450, 30))
        rig.session.clearDrawings()
        rig.point(130, 275, "row Lisbon", id: "b")
        await expect(rig, Self.frame(100, 260, 450, 30))
        rig.session.clearDrawings()
        rig.point(130, 275, "the row \"Lisbon\"", id: "q")
        await expect(rig, Self.frame(100, 260, 450, 30))
        rig.session.clearDrawings()
        rig.act("c", ["kind": "highlight", "x": 175, "y": 275, "w": 140, "h": 28, "text": "Lisbon"])
        await expect(rig, Self.frame(100, 260, 150, 30))
    }

    @Test func aCellThatShowsSomethingElseLosesItsMark() async {
        let table = Self.table(Self.cities, role: "AXTextField"), rig = rig([table])
        rig.point(450, 270, "$380")
        await expect(rig, Self.frame(400, 260, 150, 30))
        let row = (table.values[kAXChildrenAttribute] as? [Element])?[2], cell = row?.children[2].children[0].node as? FakeNode
        rig.change { cell?.values[kAXValueAttribute] = "$999" }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    // MARK: Pictures

    @Test func aPictureWithoutANameIsMarkedAsAWhole() async {
        let rig = rig([MadeUpScreen.part("AXImage", CGRect(x: 300, y: 300, width: 160, height: 120))])
        rig.point(330, 330, "the bicycle")
        await expect(rig, Self.frame(300, 300, 160, 120))
    }

    /// macOS has no kind for a picture that nobody described. Something with parts inside is none.
    @Test func whatMacOSDoesNotKnowCanBeAPicture() async {
        let picture = MadeUpScreen.part("AXUnknown", CGRect(x: 300, y: 300, width: 160, height: 120))
        let box = MadeUpScreen.part("AXUnknown", CGRect(x: 600, y: 300, width: 160, height: 120), [MadeUpScreen.part("AXGroup", CGRect(x: 610, y: 310, width: 20, height: 20))])
        let rig = rig([picture, box])
        rig.point(330, 330, "the bicycle")
        await expect(rig, Self.frame(300, 300, 160, 120))
        rig.session.clearDrawings()
        rig.point(700, 380, "the bicycle", id: "b")
        await expect(rig, nil)
    }

    @Test func aPictureIsFoundByItsDescription() async {
        let bicycle = MadeUpScreen.part("AXImage", CGRect(x: 300, y: 300, width: 160, height: 120), [], [kAXDescriptionAttribute: "Red bicycle"])
        let boat = MadeUpScreen.part("AXImage", CGRect(x: 500, y: 300, width: 160, height: 120), [], [kAXDescriptionAttribute: "Boat"])
        let rig = rig([bicycle, boat])
        rig.point(510, 330, "red bicycle")
        await expect(rig, Self.frame(300, 300, 160, 120))
    }

    @Test func aPictureWithAnotherNameIsNotMeant() async {
        let rig = rig([MadeUpScreen.part("AXImage", CGRect(x: 300, y: 300, width: 160, height: 120), [], [kAXDescriptionAttribute: "Boat"])])
        rig.point(330, 330, "the bicycle")
        await expect(rig, nil)
    }

    /// In a large picture, the mark is for something in it, and so is one with a small frame.
    @Test func somethingInAPictureKeepsItsEstimate() async {
        let rig = rig([MadeUpScreen.part("AXImage", CGRect(x: 100, y: 100, width: 700, height: 500)), MadeUpScreen.part("AXImage", CGRect(x: 100, y: 700, width: 160, height: 120))])
        rig.point(330, 330, "the bicycle", id: "a")
        await expect(rig, nil)
        rig.session.clearDrawings()
        rig.act("b", ["kind": "circle", "x": 130, "y": 730, "w": 30, "h": 30, "text": "the bell"])
        await expect(rig, nil)
        rig.session.clearDrawings()
        rig.act("c", ["kind": "highlight", "x": 185, "y": 755, "w": 150, "h": 130, "text": "the bicycle"])
        await expect(rig, Self.frame(100, 700, 160, 120))
    }

    // MARK: Out of sight

    private static func list(_ rows: [String]) -> FakeNode {
        MadeUpScreen.part("AXScrollArea", CGRect(x: 100, y: 100, width: 300, height: 200), rows.enumerated().map { index, words in
            let y = 100 + 40 * Double(index)
            return MadeUpScreen.part("AXRow", CGRect(x: 100, y: y, width: 300, height: 40), [text(words, 110, y + 10, 100)])
        })
    }

    @Test func anArrowShowsTheWayToWhatHasToBeScrolledTo() async {
        let list = Self.list(["Athens", "Berlin", "Cairo", "Dublin", "Esbjerg", "Faro", "Lisbon"]), rig = rig([list])
        rig.point(200, 280, "Lisbon")
        #expect(await rig.wait { rig.mark?.place == .away(ScreenPoint(x: 250, y: 300), .down) })
        #expect(rig.session.reply == "Here: Lisbon (further down).")
        #expect(rig.aims == [ScreenPoint(x: 250, y: 300)])
        func scroll(by distance: Double) {
            for row in list.values[kAXChildrenAttribute] as? [Element] ?? [] {
                for node in [row] + row.children {
                    guard let fake = node.node as? FakeNode, let place = fake.values[kAXPositionAttribute] as? CGPoint else { continue }
                    fake.values[kAXPositionAttribute] = CGPoint(x: place.x, y: place.y - distance)
                }
            }
        }
        rig.change { scroll(by: 120) }
        await expect(rig, Self.frame(100, 220, 300, 40), "once it shows, the mark goes around it")
        #expect(rig.session.reply == "Here: Lisbon.")
        rig.change { scroll(by: -120) }
        #expect(await rig.wait { rig.mark?.isVisible == false }, "the person has seen it")
    }

    @Test func aHeadingAndItsWordsAreOneThing() async {
        let heading = MadeUpScreen.part("AXHeading", CGRect(x: 120, y: 900, width: 200, height: 30), [Self.text("Refund policy", 122, 902, 104)], name: "Refund policy")
        let page = MadeUpScreen.part("AXScrollArea", CGRect(x: 100, y: 100, width: 600, height: 400), [heading]), rig = rig([page])
        rig.point(300, 280, "Refund policy")
        #expect(await rig.wait { rig.mark?.way == "further down" })
        rig.change { page.values[kAXSizeAttribute] = CGSize(width: 600, height: 880) }
        await expect(rig, Self.frame(122, 902, 104, 20), "its words, because a heading is as wide as the page")
        rig.session.clearDrawings()
        rig.point(600, 200, "Refund policy", id: "b")
        await expect(rig, Self.frame(122, 902, 104, 20), "far away, and still only one")
        rig.session.clearDrawings()
        rig.point(300, 915, "Refund policy", id: "c")
        await expect(rig, Self.frame(122, 902, 104, 20), "beside its words")
    }

    /// A table gives the same cells by rows and by columns. In a long one, the time is not enough for both.
    @Test func theCellsOfATableAreLookedAtOnce() async {
        let names = (1...280).map { "Village \($0)" }
        let rows = names.enumerated().map { index, name in
            MadeUpScreen.part("AXRow", CGRect(x: 100, y: 100 + 30 * Double(index), width: 300, height: 30), [Self.cell(name, 100, 100 + 30 * Double(index))])
        }
        let columns = (0..<3).map { _ in MadeUpScreen.part("AXColumn", CGRect(x: 100, y: 100, width: 150, height: 8400), names.enumerated().map { Self.cell($1, 100, 100 + 30 * Double($0)) }) }
        let table = MadeUpScreen.part("AXTable", CGRect(x: 100, y: 100, width: 300, height: 8400), rows + columns)
        let rig = rig([MadeUpScreen.part("AXScrollArea", CGRect(x: 100, y: 100, width: 300, height: 200), [table])])
        rig.point(200, 280, "Village 270")
        #expect(await rig.wait { rig.mark?.way == "further down" })
    }

    /// A list whose app does not answer until the gate opens, and a button in another window.
    private struct Busy {
        let rig: MarkRig, button: FakeNode, last: FakeNode
        let reached = DispatchSemaphore(value: 0), gate = DispatchSemaphore(value: 0), over = DispatchSemaphore(value: 0)

        @MainActor init() throws {
            let list = MarkKindTests.list((1...130).map { "Village \($0)" }), made = MadeUpScreen()
            let rows = (list.values[kAXChildrenAttribute] as? [Element] ?? []).compactMap { $0.node as? FakeNode }
            let first = try #require(rows.first)
            last = try #require(rows.last)
            button = MadeUpScreen.part("AXButton", CGRect(x: 620, y: 700, width: 80, height: 30), name: "Save")
            made.window(10, CGRect(x: 0, y: 0, width: 450, height: 1000), [list], isFull: false)
            made.window(11, CGRect(x: 600, y: 600, width: 300, height: 300), [button], isFull: false)
            rig = MarkRig(made)
            first.onAsked = { [reached, gate, over, weak first] in
                first?.onAsked = {}
                reached.signal()
                _ = gate.wait(timeout: .now() + 10)
                over.signal()
            }
        }

        var isLooking: Bool { over.wait(timeout: .now()) == .timedOut }

        /// The look for a row far down has begun, and waits for the app.
        @MainActor func looks(id: String) async {
            rig.point(200, 280, "Village 120", id: id)
            #expect(await rig.wait { reached.wait(timeout: .now()) == .success })
        }
    }

    @Test func otherMarksMoveAlongDuringALongLook() async throws {
        let busy = try Busy(), rig = busy.rig
        defer { busy.gate.signal() }
        rig.point(650, 710, "Save", id: "a")
        await expect(rig, Self.frame(620, 700, 80, 30))
        await busy.looks(id: "b")
        rig.finder.queue.sync { busy.button.values[kAXPositionAttribute] = CGPoint(x: 640, y: 720) }
        #expect(await rig.wait { rig.mark?.frame == Self.frame(640, 720, 80, 30) })
        #expect(busy.isLooking, "the look still goes on")
    }

    @Test func aLookForAMarkThatIsOverEndsEarly() async throws {
        let busy = try Busy(), rig = busy.rig
        var asked = 0
        busy.last.onAsked = { asked += 1 }
        await busy.looks(id: "a")
        rig.session.clearDrawings()
        busy.gate.signal()
        rig.point(650, 710, "Save", id: "b")
        await expect(rig, Self.frame(620, 700, 80, 30))
        #expect(rig.finder.looks.sync { asked } == 0)
    }

    @Test func aLookThatStillRunsAtStopDrawsNothing() async throws {
        let busy = try Busy(), rig = busy.rig
        await busy.looks(id: "a")
        rig.session.stop()
        busy.gate.signal()
        try await Task.sleep(for: .milliseconds(400))
        #expect(rig.session.drawings.isEmpty)
    }

    @Test func aLookWaitsForAStepAndLosesNoTime() async throws {
        let list = Self.list((1...130).map { "Village \($0)" }), rig = rig([list])
        let first = try #require((list.values[kAXChildrenAttribute] as? [Element])?.first?.node as? FakeNode)
        let asked = OSAllocatedUnfairLock(initialState: 0)
        first.onAsked = { asked.withLock { $0 += 1 } }
        rig.finder.hold(true)
        rig.point(200, 280, "Village 120")
        try await Task.sleep(for: .seconds(MarkFinder.longest + 0.2))
        #expect(asked.withLock { $0 } == 0 && rig.mark?.place == nil && rig.session.drawings.count == 1, "the estimate shows meanwhile")
        rig.finder.hold(false)
        #expect(await rig.wait { rig.mark?.way == "further down" })
    }

    /// Such as a closed drawer beside a page.
    @Test(arguments: [(-400.0, 0.0), (0, -300)]) func whatNoScrollingBringsGetsNoArrow(_ x: Double, _ y: Double) async {
        let drawer = MadeUpScreen.part("AXButton", CGRect(x: 120 + x, y: 150 + y, width: 80, height: 30), name: "Settings")
        let page = MadeUpScreen.part("AXScrollArea", CGRect(x: 100, y: 100, width: 600, height: 600), [drawer])
        let rig = rig([page])
        rig.point(300, 280, "Settings", id: "a")
        await expect(rig, nil)
        #expect(rig.mark?.way == "")
        rig.session.clearDrawings()
        // The page is scrolled halfway, so there is something on that side.
        let bar = MadeUpScreen.part("AXScrollBar", nil, [], [kAXValueAttribute: 0.5 as NSNumber])
        rig.change { page.values[x < 0 ? kAXHorizontalScrollBarAttribute : kAXVerticalScrollBarAttribute] = Element(bar) }
        rig.point(300, 280, "Settings", id: "b")
        #expect(await rig.wait { rig.mark?.way == (x < 0 ? "further left" : "further up") })
    }

    @Test func ofTwoThingsOutOfSightNoneIsGuessed() async {
        let rig = rig([Self.list(["Athens", "Berlin", "Cairo", "Dublin", "Esbjerg", "Lisbon", "Lisbon"])])
        rig.point(600, 280, "Lisbon")
        await expect(rig, nil)
        #expect(rig.mark?.way == "")
    }
}
