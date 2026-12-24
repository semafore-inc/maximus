import ApplicationServices
import MaximusKit
import Testing

@testable import MaximusSystem

/// A made-up control. No test here asks another app anything.
final class FakeNode: AccessibleNode {
    var values: [String: Any]
    /// Attributes for which the app does not answer.
    var silent: Set<String> = []
    var owner: Owner?
    var isSecureInputOn = false
    var id: AnyHashable { ObjectIdentifier(self) }

    init(_ role: String, _ values: [String: Any] = [:], app: Owner? = Owner(name: "Mail", bundle: "com.example.mail", isMaximus: false)) {
        self.values = values.merging([kAXRoleAttribute: role]) { $1 }
        owner = app
    }

    func read(_ name: String) throws -> Any? {
        if silent.contains(name) { throw NoAnswer() }
        return values[name]
    }
}

struct AccessibilityTests {
    /// Joins a control to what it holds, both ways, and gives every one of them the same window.
    @discardableResult private func tree(_ top: FakeNode, _ children: [FakeNode], window: FakeNode? = nil) -> Element {
        top.values[kAXChildrenAttribute] = children.map(Element.init)
        for child in children {
            child.values[kAXParentAttribute] = Element(top)
            if let window { child.values[kAXWindowAttribute] = Element(window) }
        }
        return Element(top)
    }

    private func text(_ label: String, _ value: String, role: String = "AXTextField") -> FakeNode {
        FakeNode(role, [kAXTitleAttribute: label, kAXValueAttribute: value])
    }

    @Test func aWordInsideAButtonIsReadAsTheButton() {
        let word = FakeNode("AXStaticText", [kAXValueAttribute: "Send"])
        let group = FakeNode("AXGroup")
        let button = FakeNode("AXButton", [kAXTitleAttribute: "Send now"])
        tree(group, [word])
        tree(button, [group])
        let place = AccessibilityReader.reading(of: Element(word), isFocus: false).at
        #expect(place == Place(found: true, label: "Send now", role: "button", secure: false, app: "Mail", bundle: "com.example.mail"))
        let loose = FakeNode("AXStaticText", [kAXValueAttribute: "Only words"])
        tree(FakeNode("AXGroup"), [loose])
        #expect(AccessibilityReader.reading(of: Element(loose), isFocus: false).at.role == "static text")
    }

    @Test func labelsComeFromTheFirstPlaceThatHasOne() {
        #expect(Element(FakeNode("AXButton", [kAXTitleAttribute: "  ", kAXDescriptionAttribute: "Bold"])).label == "Bold")
        let title = Element(FakeNode("AXStaticText", [kAXValueAttribute: "Name"]))
        #expect(Element(FakeNode("AXTextField", [kAXTitleUIElementAttribute: title])).label == "Name")
        let button = FakeNode("AXButton")
        tree(button, [FakeNode("AXImage"), FakeNode("AXStaticText", [kAXValueAttribute: "Pay"])])
        #expect(Element(button).label == "Pay")
        #expect(Element(FakeNode("AXTextField", [kAXPlaceholderValueAttribute: "Search"])).label == "Search")
        #expect(Element(FakeNode("AXButton", [kAXHelpAttribute: "Opens a list"])).label == "Opens a list")
        #expect(Element(FakeNode("AXButton")).label.isEmpty)
    }

    @Test func passwordsAreNeverRead() {
        let field = FakeNode("AXTextField", [kAXSubroleAttribute: "AXSecureTextField", kAXValueAttribute: "hunter2"])
        let hidden = AccessibilityReader.reading(of: Element(field), isFocus: true)
        #expect(hidden.at.secure == true && hidden.value == nil && hidden.at.role == "secure text field")

        let plain = text("Code", "1234")
        #expect(AccessibilityReader.reading(of: Element(plain), isFocus: true).value == "1234")
        plain.isSecureInputOn = true
        let guarded = AccessibilityReader.reading(of: Element(plain), isFocus: true)
        #expect(guarded.at.secure == true && guarded.value == nil, "macOS says that a password is being typed")
    }

    /// Such a list could leave out the very thing that matters, so nothing of it is offered for a yes.
    @Test func aWindowThatIsOnlyPartlyReadGivesNoList() {
        let (window, code) = (FakeNode("AXWindow"), text("Code", "hunter2"))
        tree(window, [text("To", "priya@example.com"), code])
        #expect(WindowReader.context(Element(window))?.count == 3)
        code.silent = [kAXSubroleAttribute]
        #expect(
            WindowReader.context(Element(window)) == nil, "it could be a password field")
        code.silent = []
        code.values[kAXChildrenAttribute] = ["not a control"]
        #expect(WindowReader.context(Element(window)) == nil, "something in it could not be understood")
        window.isSecureInputOn = true
        #expect(WindowReader.context(Element(window)) == nil, "macOS says that a password is being typed")
    }

    @Test func aControlThatDoesNotAnswerIsNotCalledSafe() {
        let field = text("Note", "hello")
        field.silent = [kAXSubroleAttribute]
        #expect(Element(field).place.secure == nil && Element(field).openText == nil)
        #expect(Element(FakeNode("AXButton", app: nil)).place == Place(found: false, secure: nil))
        let own = FakeNode("AXButton", app: Owner(name: "Maximus", bundle: "own", isMaximus: true))
        #expect(Element(own).place.own)
    }

    private func mail(_ parts: [FakeNode]) -> (window: FakeNode, send: Element) {
        let window = FakeNode("AXWindow", [kAXTitleAttribute: "New message"])
        let send = FakeNode("AXButton", [kAXTitleAttribute: "Send"])
        tree(window, parts + [send], window: window)
        return (window, Element(send))
    }

    @Test func anApprovalListsTheWholeMessage() {
        let recipients = FakeNode("AXGroup")
        let mail = mail([
            recipients, text("Subject", "Spring"), text("", "Hi Priya", role: "AXTextArea"), text("Empty", "  "),
            FakeNode("AXTextField", [kAXTitleAttribute: "Key", kAXSubroleAttribute: "AXSecureTextField", kAXValueAttribute: "secret"]),
            FakeNode("AXImage", [kAXDescriptionAttribute: "chart.pdf"]),
        ])
        tree(recipients, [FakeNode("AXButton", [kAXTitleAttribute: "priya@example.com"]), FakeNode("AXButton", [kAXTitleAttribute: "Add"])])
        let reading = AccessibilityReader.reading(of: mail.send, isFocus: false)
        #expect(reading.window == "New message")
        #expect(
            reading.context == [
                Detail("Address here", "priya@example.com"), Detail("Subject", "Spring"), Detail("Text", "Hi Priya"),
                Detail("Key", "Not shown, because it is a password field"), Detail("File named here", "chart.pdf"),
                WindowReader.reminder,
            ])
        #expect(AccessibilityReader.reading(of: mail.send, isFocus: false, use: .never).context.isEmpty)
    }

    @Test func halfAMessageIsNeverShownAsAllOfIt() {
        let body = text("Message", "Hi")
        let mail = mail([text("Subject", "Spring"), body])
        body.silent = [kAXValueAttribute]
        let reading = AccessibilityReader.reading(of: mail.send, isFocus: false)
        #expect(reading.isIncomplete && reading.context.isEmpty)
        body.silent = []
        #expect(WindowReader.context(Element(mail.window), within: 0) == nil, "it takes too long")
        let crowded = self.mail([text("Subject", "Spring")] + (0...WindowReader.mostParts).map { _ in FakeNode("AXGroup") })
        #expect(AccessibilityReader.reading(of: crowded.send, isFocus: false).isIncomplete, "too much to read")
    }

    @Test func everyFailedReadIsSaid() {
        for name in [kAXTitleAttribute, kAXDescriptionAttribute, kAXRoleAttribute, kAXChildrenAttribute, kAXSubroleAttribute, kAXValueAttribute] {
            let amount = text("Amount", "9000")
            amount.values[kAXTitleAttribute] = name == kAXTitleAttribute ? "Amount" : nil
            let mail = mail([amount, text("Subject", "Spring")])
            amount.silent = [name]
            let reading = AccessibilityReader.reading(of: mail.send, isFocus: false)
            #expect(reading.isIncomplete && reading.context.isEmpty, "\(name)")
        }
        let mail = mail([text("Subject", "Spring")])
        mail.window.silent = [kAXTitleAttribute]
        #expect(AccessibilityReader.reading(of: mail.send, isFocus: false).isIncomplete, "the window's own title")
    }

    @Test func theTextOfAPageAndOfADialogIsShown() {
        let words = FakeNode("AXStaticText", [kAXValueAttribute: "Wire $9,000 to account 1234"])
        let page = FakeNode("AXWebArea")
        let paragraph = FakeNode("AXGroup")
        let icon = FakeNode("AXButton", [kAXDescriptionAttribute: "Attach"])
        tree(icon, [FakeNode("AXImage")])
        let named = FakeNode("AXLink", [kAXTitleAttribute: "See terms"])
        tree(named, [FakeNode("AXStaticText", [kAXValueAttribute: "See terms"])])
        tree(paragraph, [words])
        tree(page, [paragraph, icon, named])
        let mail = mail([page, FakeNode("AXStaticText", [kAXValueAttribute: "Outside the page"])])
        #expect(
            AccessibilityReader.reading(of: mail.send, isFocus: false).context
                == [Detail("Text", "Wire $9,000 to account 1234\nAttach\nSee terms"), WindowReader.reminder])

        let sheet = FakeNode("AXSheet")
        let yes = FakeNode("AXButton", [kAXTitleAttribute: "Delete"])
        let window = FakeNode("AXWindow", [kAXTitleAttribute: "Files"])
        tree(sheet, [FakeNode("AXStaticText", [kAXValueAttribute: "Delete 40 files for good?"]), yes], window: sheet)
        tree(window, [text("Folder", "Taxes"), sheet])
        sheet.values[kAXParentAttribute] = Element(window)
        let context = AccessibilityReader.reading(of: Element(yes), isFocus: false).context
        #expect(context.contains(Detail("Folder", "Taxes")), "the window that the sheet hangs on")
        #expect(context.contains(Detail("Text", "Delete 40 files for good?\nDelete")))
    }

    @Test func whatIsShownCountsAsMuchAsItsName() {
        let page = FakeNode("AXWebArea")
        let group = FakeNode("AXGroup", [kAXDescriptionAttribute: "account", kAXValueAttribute: "1234"])
        tree(group, [FakeNode("AXImage")])
        tree(page, [FakeNode("AXStaticText", [kAXDescriptionAttribute: "amount", kAXValueAttribute: "$9,000"]), group])
        let context = AccessibilityReader.reading(of: mail([page]).send, isFocus: false).context
        #expect(context.first == Detail("Text", "amount\n$9,000\naccount\n1234"))
    }

    @Test func choicesAreShown() {
        func box(_ role: String, _ name: String, _ value: Any, _ more: [String: Any] = [:]) -> FakeNode {
            FakeNode(role, [kAXTitleAttribute: name, kAXValueAttribute: value].merging(more) { $1 })
        }
        let mail = mail([
            box("AXPopUpButton", "From", "Savings"), box("AXCheckBox", "Every month", 1), box("AXCheckBox", "Notify me", 0),
            box("AXCheckBox", "All files", 2), box("AXRadioButton", "Express", 1), box("AXRadioButton", "Standard", 0),
            box("AXRadioButton", "Drafts", 1, [kAXSubroleAttribute: "AXTabButton"]), box("AXSlider", "Copies", 12),
        ])
        #expect(
            AccessibilityReader.reading(of: mail.send, isFocus: false).context == [
                Detail("From", "Savings"), Detail("Copies", "12"), Detail("Ticked", "Every month\nAll files (partly)\nExpress"),
                Detail("Not ticked", "Notify me"), WindowReader.reminder,
            ])
    }

    @Test func aLongPageStaysOneEntry() {
        let page = FakeNode("AXWebArea")
        tree(page, (0..<1000).map { FakeNode("AXStaticText", [kAXValueAttribute: "Line \($0)"]) })
        let context = AccessibilityReader.reading(of: mail([page]).send, isFocus: false).context
        #expect(context.count == 2 && context[0].value.hasSuffix("Line 999"), "the core lets nobody approve more than 200 entries")
    }

    /// The core refuses more than 200 entries or 200,000 characters, so the rest is counted, and covered by a code.
    @Test func whatDoesNotFitIsCountedAndStillNoticed() throws {
        func context(_ end: String, fields: Int = 0) -> [Detail] {
            let body = text("Message", String(repeating: "é", count: 200_000) + end)
            return AccessibilityReader.reading(of: mail((0..<fields).map { text("\($0)", "x") } + [body]).send, isFocus: false).context
        }
        let (one, other) = (context("to account 1234"), context("to account 9999"))
        let first = try #require(one.first)
        #expect(first.name == "Not shown" && first.isWarning && first.value.hasPrefix("80"))
        #expect(one.dropFirst() == other.dropFirst() && one != other, "the change is only in the part that is not shown")
        #expect(one == context("to account 1234"), "the same text gives the same card")
        #expect(!Detail("Not shown", "0 of 5 characters do not fit here. All is well").isWarning, "a page's own words")
        for list in [one, context("", fields: 300)] {
            #expect(list.count < 200 && list.reduce(0) { $0 + $1.name.unicodeScalars.count + $1.value.unicodeScalars.count } < 140_000)
        }
        #expect(CardText.fitted([Detail("ab", "c")]) != CardText.fitted([Detail("a", "bc")]))
        let long = Array(repeating: Detail("a", String(repeating: "b", count: 100_000)), count: 2)
        #expect(CardText.fitted(long) != CardText.fitted([long[0], Detail("ab", String(repeating: "b", count: 99_999))]))
    }

    /// The core counts what the control holds as well, and shows it in a row of its own.
    @Test func aLongTextWithTheKeyboardIsCutOpenly() {
        func reading(_ end: String) -> ControlReading {
            let body = text("Message", String(repeating: "a", count: 90_000) + end)
            _ = mail([body])
            return AccessibilityReader.reading(of: Element(body), isFocus: true)
        }
        let (one, other) = (reading("1234"), reading("9999"))
        #expect(one.value?.count == CardText.longestValue && one.value == other.value)
        #expect(one.context.first?.isWarning == true && one.context.first != other.context.first)
        let alone = AccessibilityReader.reading(of: Element(text("Note", String(repeating: "a", count: 90_000))), isFocus: true)
        #expect(alone.context.count == 1 && alone.context[0].isWarning, "even without a window")
    }

    /// Any control can turn out to need a yes, such as a card on a page. Then its window has to be read too.
    @Test func aWindowThatWasNotReadSaysSo() {
        let card = FakeNode("AXGroup", [kAXDescriptionAttribute: "Pay"])
        let mail = mail([text("Amount", "9000"), card])
        let quick = AccessibilityReader.reading(of: Element(card), isFocus: false)
        #expect(quick.skippedWindow && quick.context.isEmpty)
        let whole = AccessibilityReader.reading(of: Element(card), isFocus: false, use: .always)
        #expect(!whole.skippedWindow && whole.context.first == Detail("Amount", "9000"))
        #expect(!AccessibilityReader.reading(of: mail.send, isFocus: false).skippedWindow)
        card.silent = [kAXWindowAttribute]
        #expect(AccessibilityReader.reading(of: Element(card), isFocus: false, use: .always).isIncomplete)
    }

    /// Makes only references. Nothing is asked of any app.
    @Test func macOSItselfSaysWhetherTwoControlsAreTheSame() {
        let own = ProcessInfo.processInfo.processIdentifier
        let (one, same, other) = (AXUIElementCreateApplication(own), AXUIElementCreateApplication(own), AXUIElementCreateSystemWide())
        #expect(RealNode(ax: one).id == RealNode(ax: same).id && RealNode(ax: one).id != RealNode(ax: other).id)
    }

    /// Apps use the same button again for another row, so only the row's words tell which one a yes is for.
    @Test func aButtonInARowBringsTheWordsOfItsRow() {
        for (container, item) in [("AXTable", "AXRow"), ("AXList", "AXGroup")] {
            let (table, row, cell) = (FakeNode(container), FakeNode(item), FakeNode("AXCell"))
            let (name, delete) = (FakeNode("AXStaticText", [kAXValueAttribute: "Taxes"]), FakeNode("AXButton", [kAXTitleAttribute: "Delete"]))
            let window = mail([table]).window
            tree(table, [row], window: window)
            tree(row, [name, cell], window: window)
            tree(cell, [delete], window: window)
            let first = AccessibilityReader.reading(of: Element(delete), isFocus: false)
            #expect(first.context.first == Detail("In the row", "Taxes\nDelete"))
            name.values[kAXValueAttribute] = "Photos"
            #expect(AccessibilityReader.reading(of: Element(delete), isFocus: false).context != first.context)
            name.silent = [kAXValueAttribute]
            #expect(AccessibilityReader.reading(of: Element(delete), isFocus: false).isIncomplete)
        }
    }

    @Test func aMenuOverAListIsNotARow() throws {
        let (list, menu) = (FakeNode("AXList"), FakeNode("AXMenu"))
        let item = FakeNode("AXMenuItem", [kAXTitleAttribute: "Delete"])
        tree(list, [menu])
        tree(menu, [item])
        #expect(try Element(item).row() == nil)
        let row = FakeNode("AXRow")
        tree(row, [menu])
        #expect(try Element(item).row() != nil, "a menu of one row")
        item.silent = [kAXRoleAttribute]
        #expect(throws: NoAnswer.self) { try Element(item).window { _ in nil } }
    }

    @Test func aNameThatCouldNotBeReadIsNotCalledSafe() {
        let button = FakeNode("AXButton", [kAXHelpAttribute: "Opens a list"])
        button.silent = [kAXTitleAttribute]
        #expect(Element(button).place.secure == nil && Element(button).place.label.isEmpty)
    }

    /// Return can send a message, so for the control with the keyboard the message counts too.
    @Test func contextIsReadForButtonsAndForTheFocus() {
        let window = FakeNode("AXWindow")
        let subject = text("Subject", "Spring")
        tree(window, [subject], window: window)
        #expect(AccessibilityReader.reading(of: Element(subject), isFocus: false).context.isEmpty)
        #expect(AccessibilityReader.reading(of: Element(subject), isFocus: true).context.first == Detail("Subject", "Spring"))
    }

    @Test func onlyABrowsersToolbarIsPartOfTheBrowser() {
        let safari = Owner(name: "Safari", bundle: "com.apple.Safari", isMaximus: false)
        let window = FakeNode("AXWindow", app: safari)
        let toolbar = FakeNode("AXToolbar", app: safari)
        let address = FakeNode("AXTextField", [kAXTitleAttribute: "Address"], app: safari)
        let page = FakeNode("AXWebArea", app: safari)
        let field = FakeNode("AXTextField", [kAXTitleAttribute: "Address"], app: safari)
        tree(window, [toolbar, page])
        tree(toolbar, [address])
        tree(page, [field])
        func part(_ node: FakeNode) -> Bool? { AccessibilityReader.reading(of: Element(node), isFocus: true).browserUI }
        #expect(part(address) == true && part(field) == false)
        toolbar.silent = [kAXParentAttribute]
        #expect(part(address) == nil, "the way up did not answer")
        toolbar.silent = []
        address.owner = Owner(name: "Mail", bundle: "com.example.mail", isMaximus: false)
        #expect(part(address) == nil, "not a browser")
        let loop = FakeNode("AXGroup", app: safari)
        loop.values[kAXParentAttribute] = Element(loop)
        #expect(part(loop) == nil, "a tree without an end")
    }
}
