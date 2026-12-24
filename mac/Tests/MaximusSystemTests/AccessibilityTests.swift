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

    @Test func aWindowThatIsOnlyPartlyReadGivesNoList() {
        let (window, code) = (FakeNode("AXWindow"), text("Code", "hunter2"))
        tree(window, [text("To", "priya@example.com"), code])
        #expect(WindowReader.context(Element(window)).count == 3)
        code.silent = [kAXSubroleAttribute]
        #expect(WindowReader.context(Element(window)).isEmpty, "it could be a password field")
        code.silent = []
        code.values[kAXChildrenAttribute] = ["not a control"]
        #expect(WindowReader.context(Element(window)).isEmpty, "something in it could not be understood")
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
                Detail("Subject", "Spring"), Detail("Text", "Hi Priya"), Detail("File named here", "chart.pdf"),
                Detail("Address here", "priya@example.com"), WindowReader.reminder,
            ])
        #expect(AccessibilityReader.reading(of: mail.send, isFocus: false, withContext: false).context.isEmpty)
    }

    @Test func halfAMessageIsNeverShownAsAllOfIt() {
        let body = text("Message", "Hi")
        let mail = mail([text("Subject", "Spring"), body])
        body.silent = [kAXValueAttribute]
        #expect(AccessibilityReader.reading(of: mail.send, isFocus: false).context.isEmpty)
        let crowded = self.mail([text("Subject", "Spring")] + (0..<4100).map { _ in FakeNode("AXGroup") })
        #expect(AccessibilityReader.reading(of: crowded.send, isFocus: false).context.isEmpty, "too much to read in time")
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
