import ApplicationServices
import MaximusKit
import Testing

@testable import MaximusSystem

/// A made-up control. No test here asks another app anything.
final class FakeNode: AskableNode {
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

    /// Answers many questions at once as a real app does, and those answers stay what they were.
    var answersAtOnce = false
    /// What happens when it is asked, before it answers.
    var onAsked: () -> Void = {}
    func asked(_ names: [String]) -> any AccessibleNode {
        onAsked()
        guard answersAtOnce else { return self }
        let known = names.map { name in (name, Result { try read(name) }.mapError { _ in NoAnswer() }) }
        return KnownNode(node: self, known: Dictionary(uniqueKeysWithValues: known))
    }

    /// What can be done with it, besides what its role says.
    var can: [String] = []
    func actions() throws -> [String] {
        if silent.contains("actions") { throw NoAnswer() }
        return can
    }

    /// Every character of its text is 8 points wide and stands in one line, unless this says how many go in a line of 20 points.
    var charactersInLine = Int.max
    func frame(of range: NSRange) throws -> CGRect? {
        if silent.contains("bounds at all") { throw NoAnswer() }
        guard let origin = values[kAXPositionAttribute] as? CGPoint, let text = values[kAXValueAttribute] as? String,
            range.location + range.length <= text.utf16.count, !silent.contains("bounds")
        else { return nil }
        let (line, column) = range.location.quotientAndRemainder(dividingBy: charactersInLine)
        return CGRect(x: origin.x + 8 * CGFloat(column), y: origin.y + 20 * CGFloat(line), width: 8 * CGFloat(range.length), height: 20)
    }
    func characters(in range: NSRange) -> String? {
        guard let text = values[kAXValueAttribute] as? NSString, range.location + range.length <= text.length else { return nil }
        return text.substring(with: range)
    }
    func shownCharacters() -> NSRange? { (values[kAXValueAttribute] as? NSString).map { NSRange(location: 0, length: $0.length) } }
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

    /// A field can be called "smart search field" and show "Search or enter website name".
    @Test func everyNameOfAControlIsRead() {
        let title = Element(FakeNode("AXStaticText", [kAXValueAttribute: "Where to"]))
        let field = FakeNode(
            "AXTextField",
            [
                kAXTitleAttribute: " ", kAXDescriptionAttribute: "smart search field", kAXTitleUIElementAttribute: title,
                kAXPlaceholderValueAttribute: "Search or enter website name", kAXHelpAttribute: "Goes to a page", kAXValueAttribute: "my words",
            ])
        #expect(Element(field).label == "smart search field")
        #expect(Element(field).otherNames == ["Where to", "Search or enter website name", "Goes to a page"], "never what it holds")
        #expect(Element(field).place.names == Element(field).otherNames, "the core gets them")

        let button = FakeNode("AXButton", [kAXTitleAttribute: "Next", kAXDescriptionAttribute: "Next", kAXHelpAttribute: "Send to all"])
        tree(button, [FakeNode("AXImage"), FakeNode("AXStaticText", [kAXValueAttribute: "Pay"])])
        #expect(Element(button).otherNames == ["Pay", "Send to all"], "each one once")

        let words = FakeNode("AXStaticText", [kAXDescriptionAttribute: "Next", kAXValueAttribute: String(repeating: "a", count: 9_000)])
        #expect(Element(words).otherNames.map(\.count) == [2_000], "the core turns down a control with a longer one")
        #expect(Element(FakeNode("AXButton", [kAXHelpAttribute: "Opens a list"])).otherNames.isEmpty, "that is its main name")
        #expect(Element(FakeNode("AXButton")).otherNames.isEmpty)
    }

    /// Some apps never answer for one of them. As before, a control with a name can be used all the same.
    @Test func anExtraNameThatDoesNotAnswerIsLeftOut() {
        let button = FakeNode("AXButton", [kAXTitleAttribute: "Bold", kAXHelpAttribute: "Makes words bold"])
        button.silent = [kAXPlaceholderValueAttribute, kAXTitleUIElementAttribute, kAXDescriptionAttribute, kAXChildrenAttribute]
        #expect(Element(button).place.label == "Bold" && Element(button).place.secure == false)
        #expect(Element(button).otherNames == ["Makes words bold"])
        // The main name is another matter.
        button.silent = [kAXTitleAttribute]
        #expect(Element(button).place.secure == nil)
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

    /// So that the bar can leave it. A button that has the keyboard shows nothing that is typed.
    @Test func theFieldForTypingHasItsPlace() {
        let frame = CGRect(x: -900, y: 40, width: 300, height: 24)
        let (field, button) = (MadeUpScreen.part("AXTextField", frame, name: "To"), MadeUpScreen.part("AXButton", frame, name: "Send"))
        #expect(AccessibilityReader.reading(of: Element(field), isFocus: true).field == frame)
        #expect(AccessibilityReader.reading(of: Element(field), isFocus: false).field == nil, "a click has its own point")
        #expect(AccessibilityReader.reading(of: Element(button), isFocus: true).field == nil)
        #expect(AccessibilityReader.reading(of: Element(text("To", "")), isFocus: true).field == nil, "it did not say")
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
                Detail("Buttons and areas", "Add\nSend"), WindowReader.reminder,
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

    /// A long chat, and below it the bar with the message, its buttons and what goes out with it.
    private func chat(_ messages: Int, bar: [FakeNode]) -> (window: FakeNode, field: FakeNode, send: FakeNode) {
        let window = FakeNode("AXWindow", [kAXTitleAttribute: "Chat"])
        let (page, history, row, frame) = (FakeNode("AXWebArea"), FakeNode("AXGroup"), FakeNode("AXGroup"), FakeNode("AXGroup"))
        let field = text("Type a message to Mom", "Hi", role: "AXTextArea")
        let send = FakeNode("AXButton", [kAXTitleAttribute: "Send"])
        tree(frame, [field], window: window)
        tree(row, [frame, send] + bar, window: window)
        tree(history, (0..<messages).map { FakeNode("AXStaticText", [kAXValueAttribute: "old\($0).pdf"]) }, window: window)
        let main = FakeNode("AXGroup")
        tree(main, [history, row], window: window)
        tree(page, [main], window: window)
        tree(window, [page], window: window)
        return (window, field, send)
    }

    @Test func onlyWhatIsAroundAMessageCounts() throws {
        let file = FakeNode("AXStaticText", [kAXValueAttribute: "taxes.pdf"])
        for (bar, hasFile) in [([], false), ([file], true)] as [([FakeNode], Bool)] {
            let chat = chat(400, bar: bar)
            for (control, isFocus) in [(chat.field, true), (chat.send, false)] {
                let reading = AccessibilityReader.reading(of: Element(control), isFocus: isFocus)
                let around = try #require(reading.around)
                #expect(around.contains(Detail("Type a message to Mom", "Hi")))
                #expect(around.filter { $0.name == "File named here" }.map(\.value) == (hasFile ? ["taxes.pdf"] : []))
            }
        }
    }

    /// The history is short enough here, so it counts as well.
    @Test func theLargestSmallGroupIsTaken() throws {
        let chat = chat(3, bar: [])
        let around = try #require(AccessibilityReader.reading(of: Element(chat.field), isFocus: true).around)
        #expect(around.contains(Detail("File named here", "old2.pdf")))
    }

    @Test func whatIsAroundIsMissingIfItIsNotCertain() {
        // The chat does not answer, and that does not matter. The bar does not, and that does.
        let slow = chat(400, bar: [])
        slow.window.silent = [kAXTitleAttribute]
        let reading = AccessibilityReader.reading(of: Element(slow.field), isFocus: true)
        #expect(reading.isIncomplete && reading.around != nil)
        let broken = FakeNode("AXGroup")
        let chat = chat(400, bar: [broken])
        broken.silent = [kAXChildrenAttribute]
        #expect(AccessibilityReader.reading(of: Element(chat.field), isFocus: true).around == nil)
        // Files and buttons are somewhere else, so the frame around the field proves nothing.
        let (window, page, frame, field) = (FakeNode("AXWindow"), FakeNode("AXWebArea"), FakeNode("AXGroup"), text("Message", "Hi"))
        tree(frame, [field], window: window)
        tree(page, [frame], window: window)
        tree(window, [page], window: window)
        #expect(AccessibilityReader.reading(of: Element(field), isFocus: true).around == nil)
        // A password is not looked around at all.
        let secret = self.chat(3, bar: [])
        secret.field.values[kAXSubroleAttribute] = "AXSecureTextField"
        #expect(AccessibilityReader.reading(of: Element(secret.field), isFocus: true).around == nil)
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
                == [Detail("Text", "Wire $9,000 to account 1234\nAttach\nSee terms\nOutside the page"), Detail("Buttons and areas", "Send"), WindowReader.reminder])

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
                Detail("Not ticked", "Notify me"), Detail("Buttons and areas", "Drafts (on)\nSend"), WindowReader.reminder,
            ])
    }

    @Test func aLongPageStaysOneEntry() {
        let page = FakeNode("AXWebArea")
        tree(page, (0..<1000).map { FakeNode("AXStaticText", [kAXValueAttribute: "Line \($0)"]) })
        let context = AccessibilityReader.reading(of: mail([page]).send, isFocus: false).context
        #expect(context.count == 3 && context[0].value.hasSuffix("Line 999"), "the core lets nobody approve more than 200 entries")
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

    /// A card that is no table keeps its button too, while the app puts another item in it.
    @Test(arguments: ["card", "nested", "heading", "label", "window", "toolbar", "link", "button", "packed", "zoom"])
    func aButtonBringsTheWordsOfTheItemItStandsIn(_ shape: String) {
        let nameKey = ["link", "button"].contains(shape) ? kAXTitleAttribute : kAXValueAttribute
        let name = FakeNode(["link": "AXLink", "button": "AXButton"][shape] ?? "AXStaticText", [nameKey: "Alice"])
        let (delete, edit) = (FakeNode("AXButton", [kAXTitleAttribute: "Delete"]), FakeNode("AXButton", [kAXTitleAttribute: "Edit"]))
        let (card, buttons) = (FakeNode("AXGroup"), FakeNode("AXGroup"))
        let window: FakeNode
        switch shape {
        case "card":
            window = mail([card]).window
            tree(card, [name, delete], window: window)
        case "nested":
            window = mail([card]).window
            tree(card, [name, buttons], window: window)
            tree(buttons, [edit, delete], window: window)
        case "heading":
            // The nearest words are the same for every item.
            window = mail([card]).window
            tree(card, [name, buttons], window: window)
            tree(buttons, [FakeNode("AXStaticText", [kAXValueAttribute: "3 files"]), delete], window: window)
        case "label":
            window = mail([card]).window
            card.values[kAXDescriptionAttribute] = "Alice"
            tree(card, [delete], window: window)
        case "window", "link": window = mail([name, delete]).window
        case "button":
            // The name is a button, and the nearest words are the same for every item.
            window = mail([card]).window
            tree(card, [name, buttons], window: window)
            tree(buttons, [FakeNode("AXStaticText", [kAXValueAttribute: "Admin"]), delete], window: window)
        case "packed":
            let header = FakeNode("AXGroup")
            window = mail([card]).window
            tree(card, [header, buttons], window: window)
            tree(header, [name], window: window)
            tree(buttons, [FakeNode("AXStaticText", [kAXValueAttribute: "3 files"]), delete], window: window)
        case "zoom":
            let toolbar = FakeNode("AXToolbar")
            window = mail([toolbar, card]).window
            tree(toolbar, [FakeNode("AXStaticText", [kAXValueAttribute: "100%"]), delete], window: window)
            tree(card, [name], window: window)
        default:
            let toolbar = FakeNode("AXToolbar", [kAXDescriptionAttribute: "toolbar"])
            window = mail([toolbar, card]).window
            tree(toolbar, [edit, delete], window: window)
            tree(card, [name], window: window)
        }
        func reading() -> ControlReading { AccessibilityReader.reading(of: Element(delete), isFocus: false) }
        let first = reading()
        #expect(first.context.contains { $0.value.contains("Alice") }, "\(first.context)")
        #expect(reading() == first)
        name.values[nameKey] = "Bob"
        if shape == "label" { card.values[kAXDescriptionAttribute] = "Bob" }
        #expect(reading().context != first.context && !reading().isIncomplete)
        name.silent = [nameKey]
        card.silent = shape == "label" ? [kAXDescriptionAttribute] : []
        #expect(reading().isIncomplete)
    }

    /// The words around the button tell the person which item it is. The rest of the window is on the card too.
    @Test func theItemComesFirst() {
        let (cards, name) = ([FakeNode("AXGroup"), FakeNode("AXGroup")], FakeNode("AXStaticText", [kAXValueAttribute: "Bob"]))
        let delete = FakeNode("AXButton", [kAXTitleAttribute: "Delete"])
        let window = mail(cards).window
        tree(cards[0], [FakeNode("AXStaticText", [kAXValueAttribute: "Alice"]), delete], window: window)
        tree(cards[1], [name, FakeNode("AXButton", [kAXTitleAttribute: "Delete"])], window: window)
        #expect(
            AccessibilityReader.reading(of: Element(delete), isFocus: false).context == [
                Detail("Around it", "Alice\nDelete"), Detail("Text", "Alice\nBob"), Detail("Buttons and areas", "Delete\nDelete\nSend"),
                WindowReader.reminder,
            ])
        // The address is what tells one from the other, and only the window says what is selected.
        cards[0].values[kAXChildrenAttribute] = [Element(FakeNode("AXStaticText", [kAXValueAttribute: "alice@example.com"])), Element(FakeNode("AXStaticText", [kAXValueAttribute: "Admin"])), Element(delete)]
        #expect(
            AccessibilityReader.reading(of: Element(delete), isFocus: false).context.prefix(2) == [
                Detail("Address here", "alice@example.com"), Detail("Around it", "alice@example.com\nAdmin\nDelete"),
            ])
        // A long list beside the button is no item, and is not read twice.
        let (bar, table) = (FakeNode("AXGroup"), FakeNode("AXTable"))
        let whole = mail([bar]).window
        tree(bar, [table, delete], window: whole)
        tree(table, [FakeNode("AXStaticText", [kAXValueAttribute: "Row"])], window: whole)
        #expect(AccessibilityReader.reading(of: Element(delete), isFocus: false).context.first == Detail("Text", "Row"))
        // A tree without an end is no reason to wait for ever.
        bar.values[kAXParentAttribute] = Element(bar)
        table.values[kAXChildrenAttribute] = [Element]()
        #expect(!AccessibilityReader.reading(of: Element(delete), isFocus: false).isIncomplete)
    }

    /// Delete in a toolbar or a menu is for what is selected.
    @Test func whatIsSelectedIsListed() {
        let (toolbar, table) = (FakeNode("AXToolbar"), FakeNode("AXTable"))
        let rows = ["Alice", "Bob"].map { FakeNode("AXRow", [kAXDescriptionAttribute: $0, kAXSelectedAttribute: $0 == "Alice"]) }
        let (delete, item) = (FakeNode("AXButton", [kAXTitleAttribute: "Delete"]), FakeNode("AXMenuItem", [kAXTitleAttribute: "Delete"]))
        let window = mail([toolbar, table]).window
        tree(toolbar, [delete], window: window)
        tree(table, rows, window: window)
        for row in rows { tree(row, [text("Name", "\(row.values[kAXDescriptionAttribute] ?? "").txt")], window: window) }
        func contexts() -> [[Detail]] {
            [delete, item].map { AccessibilityReader.reading(of: Element($0), isFocus: false, frontWindow: { _ in Element(window) }).context }
        }
        let first = contexts()
        #expect(first.allSatisfy { $0.contains(Detail("Selected", "Number 1\nAlice\nAlice.txt")) }, "\(first)")
        #expect(first[0].first?.name == "Selected", "before all fields, so that it is never cut off")
        rows[0].values[kAXSelectedAttribute] = false
        rows[1].values[kAXSelectedAttribute] = true
        #expect(contexts().allSatisfy { $0.contains(Detail("Selected", "Number 2\nBob\nBob.txt")) })
        rows[0].silent = [kAXSelectedAttribute]
        #expect(AccessibilityReader.reading(of: Element(delete), isFocus: false).isIncomplete)
    }

    @Test(arguments: ["address", "file", "box", "chosen", "same"]) func theSelectionIsNoticedWhateverTheRowsHold(_ kind: String) {
        let (table, delete) = (FakeNode("AXTable"), FakeNode("AXButton", [kAXTitleAttribute: "Delete"]))
        let rows = ["a", "b"].map { name in
            let row = FakeNode("AXRow", [kAXSelectedAttribute: name == "a"])
            let inside =
                switch kind {
                case "address": FakeNode("AXStaticText", [kAXValueAttribute: "\(name)@example.com"])
                case "file": FakeNode("AXImage", [kAXDescriptionAttribute: "\(name).pdf"])
                case "box": FakeNode("AXCheckBox", [kAXTitleAttribute: name, kAXValueAttribute: 1])
                case "chosen": FakeNode("AXPopUpButton", [kAXTitleAttribute: "Account", kAXValueAttribute: name])
                default: FakeNode("AXStaticText", [kAXValueAttribute: "Untitled"])
                }
            tree(row, [inside])
            return row
        }
        let window = mail([table, delete]).window
        tree(table, rows, window: window)
        func context() -> [Detail] { AccessibilityReader.reading(of: Element(delete), isFocus: false).context }
        let first = context()
        for row in rows { row.values[kAXSelectedAttribute] = !(row.values[kAXSelectedAttribute] as? Bool ?? false) }
        #expect(context() != first && first.first?.name == "Selected", "\(first)")
        #expect(first.first?.value.hasPrefix(kind == "same" ? "Number 1\nUntitled" : "Number 1\na") == true, "\(first)")
    }

    /// Everything that a control says about itself counts, also when it is no text.
    @Test func smallStatesAreNoticed() {
        let pages = FakeNode("AXGroup", [kAXDescriptionAttribute: "Alice, Bob"])
        let (name, account) = (FakeNode("AXStaticText", [kAXValueAttribute: "Alice"]), FakeNode("AXPopUpButton", [kAXTitleAttribute: "Alice"]))
        let bold = FakeNode("AXButton", [kAXTitleAttribute: "Bold", kAXValueAttribute: 0])
        let tab = FakeNode("AXRadioButton", [kAXTitleAttribute: "Drafts", kAXSubroleAttribute: "AXTabButton", kAXValueAttribute: 0])
        tree(pages, [name])
        let mail = mail([pages, account, bold, tab, FakeNode("AXScrollBar", [kAXValueAttribute: 0.5])])
        func context() -> [Detail] { AccessibilityReader.reading(of: mail.send, isFocus: false).context }
        var last = context()
        #expect(last.contains(Detail("Buttons and areas", "Alice\nBold (off)\nDrafts (off)\nSend")), "\(last)")
        for (node, key, value) in [(name, kAXValueAttribute, "Bob" as Any), (account, kAXTitleAttribute, "Bob"), (bold, kAXValueAttribute, 1), (tab, kAXValueAttribute, 1)] {
            node.values[key] = value
            #expect(context() != last, "\(value)")
            last = context()
        }
    }

    /// "Amount (off)" would be nonsense on a card.
    @Test func numbersAreOnlyCalledOnOrOffForAButton() {
        let mail = mail([
            FakeNode("AXStaticText", [kAXDescriptionAttribute: "Amount", kAXValueAttribute: 0]),
            FakeNode("AXHeading", [kAXDescriptionAttribute: "Invoices", kAXValueAttribute: 1]),
        ])
        #expect(AccessibilityReader.reading(of: mail.send, isFocus: false).context.first == Detail("Text", "Amount (0)\nInvoices"))
    }

    @Test func aLongTextIsNotRepeatedAtTheTop() {
        let (card, delete) = (FakeNode("AXGroup"), FakeNode("AXButton", [kAXTitleAttribute: "Delete"]))
        let long = String(repeating: "word ", count: 200)
        let window = mail([card]).window
        tree(card, [FakeNode("AXStaticText", [kAXValueAttribute: "Alice"]), FakeNode("AXStaticText", [kAXValueAttribute: long]), delete], window: window)
        let context = AccessibilityReader.reading(of: Element(delete), isFocus: false).context
        #expect(context.first == Detail("Around it", "Alice\nDelete") && context.dropFirst().first == Detail("Text", "Alice\n\(long)"))
    }

    /// As in a sheet of numbers, where a cell is selected and not its row.
    @Test func aSelectedCellHasThePlaceOfItsRowToo() {
        let table = FakeNode("AXTable")
        let cells = (0..<2).map { FakeNode("AXCell", [kAXDescriptionAttribute: "0", kAXSelectedAttribute: $0 == 0]) }
        let mail = mail([table])
        tree(table, cells.map { cell in
            let row = FakeNode("AXRow")
            tree(row, [FakeNode("AXCell"), cell])
            return row
        })
        func first() -> Detail? { AccessibilityReader.reading(of: mail.send, isFocus: false).context.first }
        #expect(first() == Detail("Selected", "Number 1.2\n0"))
        (cells[0].values[kAXSelectedAttribute], cells[1].values[kAXSelectedAttribute]) = (false, true)
        #expect(first() == Detail("Selected", "Number 2.2\n0"))
    }

    /// Reads made-up answers only. The value is left out on purpose: the control could be a password field.
    @Test func oneQuestionAsksForManyThings() throws {
        func failed(_ error: AXError) -> AXValue {
            var error = error
            return AXValueCreate(.axError, &error)!
        }
        let names = [kAXRoleAttribute, kAXTitleAttribute, kAXHelpAttribute, kAXDescriptionAttribute, kAXSubroleAttribute]
        let answers = KnownNode.answers(
            names, ["AXButton" as CFString, failed(.noValue), failed(.attributeUnsupported), failed(.cannotComplete), kCFNull])
        #expect(try answers[kAXRoleAttribute]?.get() as? String == "AXButton")
        #expect(try answers[kAXTitleAttribute]?.get() == nil && answers[kAXHelpAttribute]?.get() == nil)
        #expect(throws: NoAnswer.self) { try answers[kAXDescriptionAttribute]?.get() }
        #expect(answers[kAXSubroleAttribute] == nil, "asked again on its own")
        #expect(KnownNode.answers(names, ["AXButton" as CFString]).isEmpty, "the answers do not fit the questions")
        #expect(!KnownNode.names.contains(kAXValueAttribute))
        let live = FakeNode("AXGroup", [kAXValueAttribute: "live", kAXTitleAttribute: "live"])
        let node = KnownNode(node: live, known: answers)
        #expect(try node.read(kAXRoleAttribute) as? String == "AXButton" && node.read(kAXValueAttribute) as? String == "live")
        #expect(try node.read(kAXTitleAttribute) == nil && node.id == live.id, "no title is an answer too")
    }

    /// What macOS answers for the text area of a plain document, such as in TextEdit: an error in place of "no description".
    @Test func aTextAreaWithoutADescriptionIsAnOpenField() throws {
        var (failure, none) = (AXError.failure, AXError.attributeUnsupported)
        let failed = try #require(AXValueCreate(.axError, &failure)), nothing = try #require(AXValueCreate(.axError, &none))
        let names = [kAXRoleAttribute, kAXSubroleAttribute, kAXTitleAttribute, kAXDescriptionAttribute]
        let area = KnownNode(
            node: FakeNode("AXTextArea"), known: KnownNode.answers(names, ["AXTextArea" as CFString, nothing, nothing, failed]))
        #expect(Element(area).place.secure == false && Element(area).place.label.isEmpty)
        // For everything else an error stays an error, above all for what tells a password field.
        let unclear = KnownNode(
            node: FakeNode("AXTextArea"), known: KnownNode.answers(names, ["AXTextArea" as CFString, failed, nothing, nothing]))
        #expect(Element(unclear).place.secure == nil)
        let secret = KnownNode(
            node: FakeNode("AXTextField"),
            known: KnownNode.answers(names, ["AXTextField" as CFString, "AXSecureTextField" as CFString, nothing, failed]))
        #expect(Element(secret).place.secure == true)
    }

    /// A card can be the button itself.
    @Test func aGroupThatIsPressedBringsItsOwnWords() {
        let (card, name) = (FakeNode("AXGroup"), FakeNode("AXStaticText", [kAXValueAttribute: "Alice"]))
        let window = mail([card, FakeNode("AXStaticText", [kAXValueAttribute: "People"])]).window
        tree(card, [name], window: window)
        func context() -> [Detail] { AccessibilityReader.reading(of: Element(card), isFocus: false, use: .always).context }
        let first = context()
        name.values[kAXValueAttribute] = "Bob"
        #expect(first != context())
    }

    @Test func aBoxThatDoesNotTellItsStateIsNamed() {
        for role in ["AXCheckBox", "AXRadioButton"] {
            let box = FakeNode(role, [kAXTitleAttribute: "Every month"])
            let mail = mail([box])
            func reading() -> ControlReading { AccessibilityReader.reading(of: mail.send, isFocus: false) }
            let first = reading()
            #expect(!first.isIncomplete && first.context == [Detail("State not told", "Every month"), Detail("Buttons and areas", "Send"), WindowReader.reminder])
            for state in [0, 1] {
                box.values[kAXValueAttribute] = state
                #expect(reading().context != first.context && !reading().isIncomplete)
            }
            box.silent = [kAXValueAttribute]
            #expect(reading().isIncomplete, "no answer is something else than no state")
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
