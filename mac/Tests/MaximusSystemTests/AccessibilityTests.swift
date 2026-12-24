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

    @Test func aWindowThatIsOnlyPartlyReadSaysSoFirst() {
        let (window, code) = (FakeNode("AXWindow"), text("Code", "hunter2"))
        tree(window, [text("To", "priya@example.com"), code])
        #expect(WindowReader.context(Element(window)).count == 3)
        code.silent = [kAXSubroleAttribute]
        #expect(
            WindowReader.context(Element(window)) == [.notAllRead, Detail("To", "priya@example.com"), WindowReader.reminder],
            "it could be a password field, so it is not shown, and the list says that it is not complete")
        code.silent = []
        code.values[kAXChildrenAttribute] = ["not a control"]
        #expect(WindowReader.context(Element(window)).first == .notAllRead, "something in it could not be understood")
        window.isSecureInputOn = true
        #expect(WindowReader.context(Element(window)) == [.notAllRead], "macOS says that a password is being typed")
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
        #expect(AccessibilityReader.reading(of: mail.send, isFocus: false, withContext: false).context.isEmpty)
    }

    @Test func halfAMessageIsNeverShownAsAllOfIt() {
        let body = text("Message", "Hi")
        let mail = mail([text("Subject", "Spring"), body])
        body.silent = [kAXValueAttribute]
        let context = AccessibilityReader.reading(of: mail.send, isFocus: false).context
        #expect(context == [.notAllRead, Detail("Subject", "Spring"), WindowReader.reminder])
        let crowded = self.mail([text("Subject", "Spring")] + (0..<4100).map { _ in FakeNode("AXGroup") })
        #expect(AccessibilityReader.reading(of: crowded.send, isFocus: false).context.first == .notAllRead, "too much to read")
    }

    /// The core puts what the app sends into the card in the same order, so this comes above everything read from the window.
    @Test func everyFailedReadIsSaid() {
        for name in [kAXTitleAttribute, kAXDescriptionAttribute, kAXRoleAttribute, kAXChildrenAttribute, kAXSubroleAttribute, kAXValueAttribute] {
            let amount = text("Amount", "9000")
            amount.values[kAXTitleAttribute] = name == kAXTitleAttribute ? "Amount" : nil
            let mail = mail([amount, text("Subject", "Spring")])
            amount.silent = [name]
            let context = AccessibilityReader.reading(of: mail.send, isFocus: false).context
            #expect(context.first == .notAllRead && context.contains(Detail("Subject", "Spring")), "\(name)")
        }
        let mail = mail([text("Subject", "Spring")])
        mail.window.silent = [kAXTitleAttribute]
        #expect(AccessibilityReader.reading(of: mail.send, isFocus: false).context.first == .notAllRead, "the window's own title")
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
