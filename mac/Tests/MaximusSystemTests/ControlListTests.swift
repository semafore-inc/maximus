import ApplicationServices
import Foundation
import MaximusKit
import Testing

@testable import MaximusSystem

/// Lists of the controls on made-up screens: all of them, or none.
struct ControlListTests {
    private let world = MadeUpScreen()
    private let left = CGRect(x: 0, y: 100, width: 500, height: 500)

    private func part(_ role: String, _ x: CGFloat, _ y: CGFloat, _ width: CGFloat = 80, _ height: CGFloat = 20, _ name: String? = nil, _ more: [String: Any] = [:]) -> FakeNode {
        MadeUpScreen.part(role, CGRect(x: x, y: y, width: width, height: height), name: name, more)
    }
    private func button(_ name: String?, _ x: CGFloat, _ y: CGFloat) -> FakeNode { part("AXButton", x, y, 80, 20, name) }

    @Test func aWholeScreenIsListed() throws {
        world.menuBar(10, ["File", "Edit"])
        world.dock(["Mail", "Notes"])
        world.window(10, left, [button("Send", 10, 110), part("AXTextField", 10, 200, 200, 20, "Subject", [kAXValueAttribute: "Lunch"])])
        world.desktop([part("AXImage", 900, 100, 60, 60, "report.pdf")])
        let list = try world.read().get()
        #expect(list.map(\.label) == ["Mail", "Notes", "Send", "Subject", "File", "Edit"], "the picture of a file cannot be pressed")
        #expect(list.first { $0.label == "Send" } == ListedControl(label: "Send", role: "button", point: ScreenPoint(x: 50, y: 120)))
        #expect(list.first { $0.label == "Mail" }?.role == "dock item")
    }

    @Test func anIconOnTheDesktopThatCanBeOpenedIsListed() {
        let icon = part("AXImage", 900, 100, 60, 60, "report.pdf")
        icon.can = ["AXOpen"]
        world.desktop([icon])
        #expect(world.labels() == ["report.pdf"])
    }

    @Test func oneWithoutANameIsListedToo() {
        world.window(10, left, [button(nil, 10, 110), button("Send", 100, 110)])
        #expect(world.labels() == ["", "Send"])
    }

    @Test func theWordsInsideAControlAreItsName() {
        let row = MadeUpScreen.part("AXRow", CGRect(x: 0, y: 200, width: 400, height: 20), [
            MadeUpScreen.part("AXCell", CGRect(x: 0, y: 200, width: 400, height: 20), [
                part("AXStaticText", 0, 200, 80, 20, nil, [kAXValueAttribute: "Priya"]), part("AXStaticText", 90, 200, 80, 20, nil, [kAXValueAttribute: "Monday"]),
            ])
        ])
        let icon = part("AXButton", 10, 300, 20, 20, nil, [kAXHelpAttribute: "Opens the archive"])
        world.window(10, left, [row, icon])
        #expect(world.labels() == ["Priya", "Opens the archive"])
    }

    /// What the picture does not show stays on the Mac, also as the name of something that it does show.
    @Test func wordsThatDoNotShowAreNoName() {
        func words(_ text: String, _ y: CGFloat) -> FakeNode { part("AXStaticText", 10, y, 80, 20, nil, [kAXValueAttribute: text]) }
        let card = MadeUpScreen.part("AXButton", CGRect(x: 0, y: 150, width: 400, height: 250), [words("Scrolled away", 150), words("Shown", 220)])
        let half = MadeUpScreen.part("AXButton", CGRect(x: 0, y: 450, width: 400, height: 100), [words("Covered", 520)])
        let nowhere = MadeUpScreen.part("AXButton", CGRect(x: 200, y: 110, width: 80, height: 20), [MadeUpScreen.part("AXStaticText", nil, [], [kAXValueAttribute: "Nowhere"])])
        world.window(11, CGRect(x: 0, y: 500, width: 500, height: 100), [button("Front", 10, 550)])
        world.window(10, left, [MadeUpScreen.part("AXScrollArea", CGRect(x: 0, y: 200, width: 400, height: 200), [card]), half, nowhere])
        #expect(world.labels() == ["Front", "Shown", "", ""])
    }

    @Test func aTitleThatDoesNotShowIsNoName() {
        let title = part("AXStaticText", 10, 900, 80, 20, nil, [kAXValueAttribute: "Out of the window"])
        world.window(10, left, [part("AXTextField", 10, 200, 80, 20, nil, [kAXTitleUIElementAttribute: Element(title), kAXPlaceholderValueAttribute: "Subject"]), title])
        #expect(world.labels() == ["Subject"])
        title.values[kAXPositionAttribute] = CGPoint(x: 10, y: 180)
        #expect(world.labels() == ["Out of the window"])
    }

    /// It is in the window, but scrolled out of the part that shows.
    @Test(arguments: ["AXScrollArea", "AXWebArea"]) func aTitleThatIsScrolledAwayIsNoName(_ role: String) {
        let title = part("AXStaticText", 10, 150, 80, 20, nil, [kAXValueAttribute: "Scrolled away"])
        let field = part("AXTextField", 10, 220, 80, 20, nil, [kAXTitleUIElementAttribute: Element(title), kAXPlaceholderValueAttribute: "Subject"])
        let group = MadeUpScreen.part("AXGroup", CGRect(x: 0, y: 100, width: 400, height: 300), [title])
        world.window(10, left, [MadeUpScreen.part(role, CGRect(x: 0, y: 200, width: 400, height: 200), [group, field])])
        #expect(world.labels() == ["Subject"])
        title.values[kAXPositionAttribute] = CGPoint(x: 10, y: 205)
        #expect(world.labels() == ["Scrolled away"])
    }

    /// The Dock shows a small picture of the window, and tells its whole title. The app can even be a hidden one.
    @Test func aMinimisedWindowHasNoTitle() throws {
        world.dock(["Mail", "Notes – my diary"], minimised: ["Notes – my diary"])
        world.desktop([])
        #expect(try world.read().get().map(\.label) == ["Mail", "Minimized window"])
    }

    @Test func wordsThatCanBePressedAreAControl() {
        let words = part("AXStaticText", 10, 110, 80, 20, nil, [kAXValueAttribute: "More"])
        words.can = [kAXPressAction]
        world.window(10, left, [words, part("AXStaticText", 10, 210, 80, 20, nil, [kAXValueAttribute: "Only words"]), button("Send", 100, 110)])
        #expect(world.labels() == ["More", "Send"])
    }

    // MARK: Never what a field holds

    @Test(arguments: ["Dear Priya, lunch?", "Dear Priya", "dear   priya, LUNCH and more", "Message to Priya"]) func aNameThatComesFromTheContentsIsLeftOut(_ label: String) {
        world.window(10, left, [part("AXTextArea", 10, 200, 300, 200, label, [kAXValueAttribute: "Dear Priya, lunch? "]), button("Send", 10, 110)])
        #expect(world.labels() == [label == "Message to Priya" ? label : "", "Send"])
    }

    @Test func aSharedLetterIsNoSharedWord() {
        #expect(!ControlSearch.share("Name", "a") && !ControlSearch.share("Name", "") && !ControlSearch.share("", ""))
        #expect(ControlSearch.share("Reply to Priya", "priya") && ControlSearch.share("***", "**"))
        #expect(!ControlSearch.share("***", "words"))
    }

    @Test func aLinkInsideAFieldHasNoName() {
        let text = MadeUpScreen.part("AXTextArea", CGRect(x: 10, y: 200, width: 300, height: 200), [
            part("AXLink", 20, 210, 80, 20, "secret-plan.example"), part("AXStaticText", 20, 240, 80, 20, nil, [kAXValueAttribute: "secret words"]),
        ], name: "Message")
        world.window(10, left, [text])
        #expect(world.labels() == ["Message", ""])
    }

    @Test func aFieldOfAnotherFieldIsNoName() {
        let title = part("AXTextField", 10, 150, 80, 20, nil, [kAXValueAttribute: "typed words"])
        world.window(10, left, [part("AXTextField", 10, 200, 80, 20, nil, [kAXTitleUIElementAttribute: Element(title)]), title])
        #expect(world.labels() == ["", ""])
    }

    @Test func aPasswordFieldThatShowsMeansNoList() {
        let field = part("AXTextField", 10, 200, 80, 20, "Password", [kAXSubroleAttribute: "AXSecureTextField"])
        world.window(10, left, [field, button("Sign in", 10, 110)])
        #expect(world.gap == .password)
        field.values[kAXPositionAttribute] = nil
        #expect(world.gap == .password, "nobody knows where it is")
        // Behind another window it is not in the picture.
        field.values[kAXPositionAttribute] = CGPoint(x: 10, y: 200)
        world.window(11, left, [button("Over it", 10, 110)])
        world.panes.reverse()
        #expect(world.labels() == ["Over it"])
        world.isTypingPassword = true
        #expect(world.gap == .password)
    }

    // MARK: What the picture leaves out

    @Test func whatIsCoveredIsNotListed() throws {
        world.window(11, CGRect(x: 0, y: 100, width: 60, height: 500), [button("Front", 0, 110)])
        world.window(10, left, [button("Behind", 0, 300), button("Partly", 40, 400), button("Beside", 200, 300)])
        let list = try world.read().get()
        // The front window ends at 60, and so does what shows of its button.
        #expect(list.map(\.label) == ["Front", "Behind", "Partly", "Beside"])
        #expect(list.first { $0.label == "Partly" }?.point == ScreenPoint(x: 90, y: 410), "the middle of what shows")
        let hidden = MadeUpScreen()
        hidden.window(11, CGRect(x: 0, y: 100, width: 200, height: 500), [button("Front", 0, 110)])
        hidden.window(10, left, [button("Behind", 0, 300), button("Beside", 300, 300)])
        #expect(hidden.labels() == ["Front", "Beside"])
    }

    @Test func whatIsScrolledAwayIsNotListed() {
        let list = MadeUpScreen.part("AXScrollArea", CGRect(x: 0, y: 200, width: 400, height: 100), [
            button("Above", 0, 150), button("Shown", 0, 210), button("Below", 0, 400),
        ])
        world.window(10, left, [list, button("Send", 200, 110)])
        #expect(world.labels() == ["Shown", "Send"])
    }

    /// A page can hide something without telling, or lay a box over it.
    @Test func whatLiesUnderSomethingInTheSameWindowIsNotListed() {
        let box = MadeUpScreen.part("AXGroup", CGRect(x: 0, y: 200, width: 300, height: 100), [button("Agree", 10, 210)])
        world.window(10, left, [button("Buy", 10, 250), button("Send", 350, 250), box])
        #expect(world.labels() == ["Send", "Agree"])
    }

    @Test func hiddenAppsAndMaximusAreLeftOutAndCoverNothing() {
        world.window(MadeUpScreen.own, left, [button("Allow once", 10, 110)], bundle: "ai.example.maximus")
        world.window(12, left, [button("Diary", 10, 110)], bundle: "com.example.diary")
        world.window(10, left, [button("Send", 10, 110)])
        #expect(world.labels(hidden: ["com.example.diary"]) == ["Send"])
    }

    @Test func aPageOfAHiddenAppInsideAWindowMeansNoList() {
        let page = part("AXWebArea", 10, 200, 100, 100)
        world.window(10, left, [page, button("Send", 10, 110)])
        page.owner = MadeUpScreen.owner(12, "com.example.diary")
        #expect(world.read(hidden: ["com.example.diary"]) == .failure(.hidden))
    }

    // MARK: No list with a gap

    @Test(arguments: [kAXRoleAttribute, kAXSubroleAttribute, kAXChildrenAttribute, kAXPositionAttribute, kAXTitleAttribute, "actions"])
    func anAppThatDoesNotAnswerMeansNoList(_ question: String) {
        let group = part("AXGroup", 10, 200)
        world.window(10, left, [button("Send", 10, 110), group])
        #expect(world.labels() == ["Send"])
        group.silent = [question]
        #expect(question == kAXTitleAttribute || world.gap == .silent)
    }

    @Test func aControlWithoutAPlaceMeansNoList() {
        world.window(10, left, [button("Send", 10, 110), MadeUpScreen.part("AXButton", nil, name: "Somewhere")])
        #expect(world.gap == .silent)
        let other = MadeUpScreen()
        other.window(10, left, [button("Send", 10, 110), part("AXButton", .nan, 110, .nan, .infinity, "Somewhere")])
        #expect(other.gap == .silent)
    }

    @Test(arguments: ["AXGroup", "AXImage", "AXCanvas", "AXUnknown", "AXWebArea"]) func aDrawingAreaMeansNoList(_ role: String) {
        let area = part(role, 10, 200, 300, 300)
        world.window(10, left, [button("Send", 10, 110), area])
        #expect(world.gap == .undescribed)
        area.values[kAXSizeAttribute] = CGSize(width: 40, height: 40)
        #expect(world.labels() == ["Send"], "a gap between two controls")
    }

    @Test func aPictureWithANameIsOnlyAPicture() {
        world.window(10, left, [button("Send", 10, 110), part("AXImage", 10, 200, 300, 300, "A cat")])
        #expect(world.labels() == ["Send"])
    }

    @Test func aWindowThatTellsNothingMeansNoList() {
        let own = part("AXButton", 5, 105, 10, 10, nil, [kAXSubroleAttribute: "AXCloseButton"])
        world.window(10, left, [own, part("AXStaticText", 100, 100, 80, 20, "Game")])
        #expect(world.gap == .undescribed)
        let scrolled = MadeUpScreen()
        let bar = part("AXScrollBar", 390, 200, 10, 300)
        scrolled.window(10, left, [button("Send", 10, 110), MadeUpScreen.part("AXScrollArea", CGRect(x: 0, y: 200, width: 400, height: 300), [bar])])
        #expect(scrolled.gap == .undescribed)
    }

    @Test func aWindowThatNoAppNamesMeansNoList() {
        world.pane(20, CGRect(x: 600, y: 100, width: 200, height: 200))
        world.window(10, left, [button("Send", 10, 110)])
        #expect(world.gap == .undescribed)
        world.panes[0] = Pane(number: 1, process: 20, bundle: nil, frame: CGRect(x: -500, y: 0, width: 100, height: 100), layer: 0)
        #expect(world.labels() == ["Send"], "outside the picture")
    }

    /// It would hide every control behind it without a word.
    @Test func aWindowThatCanBeSeenThroughMeansNoList() {
        let glass = world.window(20, MadeUpScreen.area, [button("Glass", 900, 900)], layer: 3)
        world.window(10, left, [button("Send", 10, 110)])
        #expect(world.labels() == ["Glass"], "it is solid")
        glass.values[kAXSizeAttribute] = CGSize(width: 1000, height: 1000)
        world.pane(20, MadeUpScreen.area, layer: 3)
        world.panes = [world.panes[2], world.panes[1]]
        #expect(world.gap == .undescribed)
    }

    /// What answers in its middle is the window behind it, and that one hides nothing.
    @Test(arguments: [CGRect(x: 0, y: 0, width: 1000, height: 1000), CGRect(x: 0, y: 100, width: 500, height: 500)]) func aWindowThatOnlyLooksLikeTheOneBehindItMeansNoList(_ frame: CGRect) {
        // Its app is read because of this one.
        world.window(10, CGRect(x: 600, y: 700, width: 100, height: 100), [button("Small", 610, 710)], layer: 5)
        world.pane(20, frame, layer: 3)
        world.window(10, frame, [button("Send", 10, 110)])
        #expect(world.gap == .undescribed, "\(world.labels() ?? [])")
    }

    /// An app can draw all of it, and tell macOS only what kind of thing it is.
    @Test(arguments: ["AXTable", "AXOutline", "AXList", "AXGrid", "AXBrowser", "AXToolbar", "AXMenuBar", "AXHeading"])
    func aListOrBarWithoutAnythingInItMeansNoList(_ role: String) {
        let empty = part(role, 0, 200, 300, 60)
        world.window(10, left, [button("Send", 10, 110), empty])
        #expect(world.gap == .undescribed)
        // What takes no place, cannot be seen, or only names a column tells nothing either.
        empty.values[kAXChildrenAttribute] = [part("AXColumn", 0, 200, 300, 60), part("AXGroup", 10, 210, 0, 0), part("AXGroup", 10, 2000)].map(Element.init)
        #expect(world.gap == .undescribed)
        empty.can = [kAXPressAction]
        #expect(world.gap == .undescribed, "one place to press says nothing about the rest")
        empty.values[kAXChildrenAttribute] = [Element(button("Row", 10, 210))]
        empty.can = []
        #expect(world.labels() == ["Send", "Row"])
    }

    @Test func aSmallEmptyBarAndAHeadingWithAName() {
        world.window(10, left, [button("Send", 10, 110), part("AXToolbar", 0, 200, 300, 20), part("AXHeading", 0, 300, 300, 60, "News")])
        #expect(world.labels() == ["Send"])
    }

    /// The things inside have no place of their own, but what is in them has.
    @Test func whatIsDeeperInsideCountsToo() {
        let group = MadeUpScreen.part("AXGroup", nil, [button("Row", 10, 210)])
        world.window(10, left, [MadeUpScreen.part("AXList", CGRect(x: 0, y: 200, width: 300, height: 200), [group])])
        #expect(world.labels() == ["Row"])
    }

    @Test func aWindowThatMovesMeansNoList() {
        world.window(10, left, [button("Send", 10, 110)])
        var looks = 0
        world.onPanes = { [world] in
            looks += 1
            if looks == 2 { world.pane(11, CGRect(x: 0, y: 0, width: 10, height: 10)) }
        }
        #expect(world.gap == .moved)
    }

    @Test func thereIsAnEnd() {
        world.window(10, CGRect(x: 0, y: 0, width: 1000, height: 1000), (0..<201).map { button("\($0)", CGFloat($0 % 10) * 100, CGFloat($0 / 10) * 40) })
        #expect(world.gap == .many)
        #expect(world.read(seconds: -1) == .failure(.slow))
        #expect(world.read(isStopped: { true }) == .failure(.stopped))
        world.isAllowed = false
        #expect(world.gap == .notAllowed)
    }

    @Test func rowsThatCannotBeSeenCostNothing() {
        let rows = (0..<5000).map { MadeUpScreen.part("AXRow", CGRect(x: 0, y: 200 + 20 * $0, width: 400, height: 20), [part("AXGroup", 0, CGFloat(200 + 20 * $0))], name: "Row \($0)") }
        let table = MadeUpScreen.part("AXScrollArea", CGRect(x: 0, y: 200, width: 400, height: 100), rows)
        world.window(10, left, [table])
        #expect(world.labels() == (0..<5).map { "Row \($0)" })
    }

    // MARK: Menus, sheets and the right side of the menu bar

    @Test func anOpenMenuIsListedAndAClosedOneIsNot() {
        func menu(_ x: CGFloat, _ name: String) -> FakeNode {
            MadeUpScreen.part("AXMenu", CGRect(x: x, y: 40, width: 100, height: 60), [part("AXMenuItem", x, 45, 100, 20, name)])
        }
        let closed = MadeUpScreen.part("AXPopUpButton", CGRect(x: 200, y: 300, width: 80, height: 20), [menu(700, "Not open")], name: "Size")
        world.window(10, menu(10, "x").frameNow, [part("AXMenuItem", 10, 45, 100, 20, "Save")], layer: Pane.menuLayer, top: "AXMenu", isListed: false)
        world.window(10, left, [button("Send", 10, 110), closed])
        #expect(world.labels() == ["Send", "Size", "Save"])
    }

    @Test func aSheetCoversItsWindow() {
        let sheet = MadeUpScreen.part("AXSheet", CGRect(x: 100, y: 200, width: 200, height: 200), [button("Delete", 110, 210)])
        world.pane(10, CGRect(x: 100, y: 200, width: 200, height: 200), top: sheet)
        world.window(10, left, [button("Behind", 150, 300), button("Send", 10, 110), sheet])
        #expect(world.labels() == ["Send", "Delete"])
    }

    @Test func theRightSideOfTheMenuBarIsListed() {
        world.menuBar(10, ["File"])
        let clock = part("AXMenuBarItem", 900, 0, 60, 30, "Clock")
        clock.owner = MadeUpScreen.owner(5, "com.example.centre")
        world.panes.insert(Pane(number: 99, process: 5, bundle: "com.example.centre", frame: CGRect(x: 900, y: 0, width: 60, height: 30), layer: Pane.statusLayer), at: 0)
        #expect(world.gap == .undescribed, "nobody tells what it is")
        let known = MadeUpScreen()
        known.pane(5, CGRect(x: 900, y: 0, width: 60, height: 30), layer: Pane.statusLayer, top: clock)
        known.menuBar(10, ["File"])
        #expect(known.labels() == ["File", "Clock"])
    }

    @Test func whatIsLeftOfAnAreaIsRight() {
        let whole = CGRect(x: 0, y: 0, width: 10, height: 10)
        let left = whole.remaining(under: [CGRect(x: 2, y: 2, width: 3, height: 3), CGRect(x: 20, y: 0, width: 5, height: 5)])
        #expect(left.reduce(0) { $0 + $1.area } == 91 && left.count == 4)
        #expect(whole.remaining(under: [whole.insetBy(dx: -1, dy: -1)]).isEmpty)
        #expect(whole.remaining(under: [whole.offsetBy(dx: 10, dy: 0)]) == [whole], "it only touches")
    }
}

extension FakeNode {
    var frameNow: CGRect { (try? Element(self).frame()) ?? .zero }
}
