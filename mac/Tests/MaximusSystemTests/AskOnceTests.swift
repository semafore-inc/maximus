import ApplicationServices
import MaximusKit
import Testing

@testable import MaximusSystem

/// What another app was asked during one look. Every question takes its time, whether it is for one thing or for nine.
private final class Asked {
    private(set) var questions = 0
    /// Each thing that was asked, with the number of times.
    private(set) var times: [Thing: Int] = [:]
    struct Thing: Hashable { let id: AnyHashable, name: String }

    func note(_ id: AnyHashable, _ names: [String]) {
        questions += 1
        for name in names { times[Thing(id: id, name: name), default: 0] += 1 }
    }
    func of(_ node: FakeNode, _ name: String) -> Int { times[Thing(id: node.id, name: name)] ?? 0 }
}

/// A control of a made-up app that answers many things at once, as a real one does.
private struct AskedNode: AskableNode {
    let node: FakeNode, app: Asked
    var answersMany = true

    func read(_ name: String) throws -> Any? {
        app.note(node.id, [name])
        return wrap(try node.read(name))
    }

    func asked(_ names: [String]) -> any AccessibleNode {
        guard answersMany else {
            app.note(node.id, ["many at once"])
            return self
        }
        app.note(node.id, names)
        let answers = names.map { name in (name, Result { wrap(try node.read(name)) }.mapError { _ in NoAnswer(why: name) }) }
        return KnownNode(node: self, known: Dictionary(uniqueKeysWithValues: answers))
    }

    private func wrap(_ value: Any?) -> Any? {
        if let one = value as? Element { return wrapped(one) }
        if let many = value as? [Element] { return many.map(wrapped) }
        return value
    }
    private func wrapped(_ one: Element) -> Element {
        Element(AskedNode(node: one.node as! FakeNode, app: app, answersMany: answersMany))
    }

    var owner: Owner? { node.owner }
    var isSecureInputOn: Bool { node.isSecureInputOn }
    var id: AnyHashable { node.id }
    func actions() throws -> [String] { try node.actions() }
    func frame(of range: NSRange) throws -> CGRect? { try node.frame(of: range) }
    func characters(in range: NSRange) throws -> String? { node.characters(in: range) }
    func shownCharacters() throws -> NSRange? { node.shownCharacters() }
}

struct AskOnceTests {
    private static func word(_ words: String) -> FakeNode { FakeNode("AXStaticText", [kAXValueAttribute: words]) }

    /// Joins them both ways.
    @discardableResult private static func join(_ top: FakeNode, _ children: [FakeNode]) -> FakeNode {
        top.values[kAXChildrenAttribute] = children.map(Element.init)
        for child in children { child.values[kAXParentAttribute] = Element(top) }
        return top
    }

    /// A window with a list, fields with and without a name of their own, a password, a menu, a tick and buttons.
    private struct Things {
        let window = FakeNode("AXWindow", [kAXTitleAttribute: "Things"])
        let send = FakeNode("AXButton")
        let secret = FakeNode("AXTextField", [kAXSubroleAttribute: "AXSecureTextField", kAXValueAttribute: "hunter2"])
        let note = FakeNode("AXTextArea", [kAXTitleAttribute: "Note", kAXValueAttribute: "See you at nine"])
        let caption = AskOnceTests.word("Recipient")

        init(rows: Int) {
            let list = join(
                FakeNode("AXTable"),
                (1...rows).map { row in
                    let cells = ["Lamp \(row)", "\(row) USD"].map { join(FakeNode("AXCell"), [AskOnceTests.word($0)]) }
                    let one = join(FakeNode("AXRow"), cells)
                    one.values[kAXSelectedAttribute] = row == 2
                    return one
                })
            let to = FakeNode("AXTextField", [kAXTitleUIElementAttribute: Element(caption), kAXValueAttribute: "priya@example.com"])
            let menu = FakeNode("AXPopUpButton", [kAXTitleAttribute: "Size", kAXValueAttribute: "Large"])
            let tick = FakeNode("AXCheckBox", [kAXTitleAttribute: "Gift", kAXValueAttribute: 1])
            let form = join(FakeNode("AXGroup"), [caption, to, note, secret, menu, tick, join(send, [AskOnceTests.word("Send")])])
            join(window, [join(FakeNode("AXScrollArea"), [list]), form, AskOnceTests.word("invoice.pdf")])
        }
    }

    /// Some things are asked again on purpose: whether a field hides what it holds, just before that is asked. And what was
    /// asked alone, such as the role of a group while climbing, comes again among nine.
    private static func askedAgain(_ app: Asked) -> [String] {
        let most = [kAXSubroleAttribute: 3, kAXRoleAttribute: 3, kAXParentAttribute: 3]
        return app.times.filter { $0.value > most[$0.key.name] ?? 1 }.map { "\($0.key.name) \($0.value) times" }
    }

    @Test func eachThingIsAskedOnlyOnce() throws {
        let things = Things(rows: 40), app = Asked()
        let asking = { (node: FakeNode) in Element(AskedNode(node: node, app: app)) }
        let look = WindowReader.look(asking(things.window), control: asking(things.send))
        #expect(look.end == .whole)
        #expect(Self.askedAgain(app) == [])
        // It was four for each part.
        #expect(app.questions <= 2 * look.parts + 20)
    }

    private static let form = [
        Detail("Recipient", "priya@example.com"), Detail("Note", "See you at nine"),
        Detail("Password", "Not shown, because it is a password field"), Detail("Size", "Large"),
    ]
    /// Written down from the reader that kept no answers. Only the reminder at its end is left out.
    private static let card =
        form + [Detail("Ticked", "Gift"), Detail("Around it", "Recipient\nSend"), Detail("Selected", "Number 2\nLamp 2\n2 USD")]
        + form + [
            Detail("File named here", "invoice.pdf"), Detail("Ticked", "Gift"),
            Detail("Text", "Lamp 1\n1 USD\nLamp 2\n2 USD\nRecipient"), Detail("Buttons and areas", "Send"),
        ]

    @Test(arguments: [true, false]) func theCardSaysTheSameAsBefore(answersMany: Bool) throws {
        let things = Things(rows: 2), app = Asked()
        let asking = { (node: FakeNode) in Element(AskedNode(node: node, app: app, answersMany: answersMany)) }
        let card = try #require(WindowReader.context(asking(things.window), control: asking(things.send)))
        #expect(card.dropLast() == Self.card)
    }

    @Test func aPasswordIsNeverAskedFor() throws {
        let things = Things(rows: 2), app = Asked()
        let asking = { (node: FakeNode) in Element(AskedNode(node: node, app: app)) }
        _ = WindowReader.look(asking(things.window), control: asking(things.send))
        _ = try ItemWords.around(asking(things.send), until: .distantFuture, isHidden: { _ in false })
        #expect(app.of(things.secret, kAXSubroleAttribute) > 0)
        #expect(app.of(things.secret, kAXValueAttribute) == 0)
    }

    /// What is right around a control is counted first, and then read.
    @Test func whatIsAroundAControlIsAskedOnlyOnce() throws {
        let things = Things(rows: 2), app = Asked()
        let plain = try ItemWords.around(Element(things.send), until: .distantFuture, isHidden: { _ in false })
        let once = try ItemWords.around(
            Element(AskedNode(node: things.send, app: app)), until: .distantFuture, isHidden: { _ in false })
        #expect(once.details == plain.details)
        #expect(once.climbed == plain.climbed)
        #expect(plain.details?.isEmpty == false)
        #expect(Self.askedAgain(app) == [])
    }

    /// Nothing is kept for the next look, or the card would miss a change.
    @Test func theNextLookAsksAgain() throws {
        let things = Things(rows: 2), app = Asked()
        let window = Element(AskedNode(node: things.window, app: app))
        let first = WindowReader.context(window)
        things.note.values[kAXValueAttribute] = "See you at ten"
        let second = try #require(WindowReader.context(window))
        #expect(first != second)
        #expect(second.contains(Detail("Note", "See you at ten")))
    }

    /// An app that did not answer is asked again, in the second try and also within one.
    @Test func noAnswerIsNotKept() throws {
        let things = Things(rows: 2), app = Asked()
        things.note.silent = [kAXValueAttribute]
        let note = Answers().keeping(Element(AskedNode(node: things.note, app: app)))
        #expect(throws: NoAnswer.self) { try note.read(kAXValueAttribute) }
        things.note.silent = []
        #expect(try note.read(kAXValueAttribute) as? String == "See you at nine")
    }

    @Test func theSecondTryAsksAgain() throws {
        let things = Things(rows: 2), app = Asked()
        things.note.silent = [kAXValueAttribute]
        #expect(WindowReader.look(Element(AskedNode(node: things.window, app: app))).end == .noAnswer)
        #expect(app.of(things.note, kAXValueAttribute) == 2)
        #expect(app.of(things.window, kAXChildrenAttribute) == 2)
    }

    /// Someone can press "Hide" while the window is read.
    @Test func aFieldThatHidesItsTextMeanwhileIsNotRead() throws {
        let field = FakeNode("AXTextField", [kAXTitleAttribute: "Code", kAXValueAttribute: "hunter2"]), app = Asked()
        let answers = Answers()
        let first = answers.keeping(Element(AskedNode(node: field, app: app))).asked
        // Something else was asked in between.
        _ = try answers.keeping(Element(AskedNode(node: FakeNode("AXGroup"), app: app))).read(kAXRoleAttribute)
        #expect(try first.read(kAXSubroleAttribute) == nil)
        field.values[kAXSubroleAttribute] = "AXSecureTextField"
        #expect(throws: NoAnswer.self) { try first.read(kAXValueAttribute) }
        #expect(app.of(field, kAXValueAttribute) == 0)
        field.values[kAXSubroleAttribute] = nil
        #expect(try first.read(kAXValueAttribute) as? String == "hunter2")
        field.values[kAXSubroleAttribute] = "AXSecureTextField"
        #expect(throws: NoAnswer.self) { try first.read(kAXValueAttribute) }
        field.silent = [kAXSubroleAttribute]
        #expect(throws: NoAnswer.self) { try first.read(kAXValueAttribute) }
    }

    /// A sheet can have thousands of cells that are fields.
    @Test func aTableOfFieldsIsNotAskedMoreThanBefore() throws {
        let cells = (1...50).map { FakeNode("AXTextField", [kAXTitleAttribute: "Cell", kAXValueAttribute: "\($0)"]) }
        let window = Self.join(FakeNode("AXWindow"), cells), app = Asked()
        #expect(WindowReader.look(Element(AskedNode(node: window, app: app))).end == .whole)
        #expect(app.questions <= 2 * cells.count + 5)
    }

    @Test func aLaterErrorCountsMoreThanAnEarlierAnswer() throws {
        let field = FakeNode("AXTextField"), app = Asked(), answers = Answers()
        let first = answers.keeping(Element(AskedNode(node: field, app: app)))
        #expect(try first.read(kAXSubroleAttribute) == nil)
        field.silent = [kAXSubroleAttribute]
        #expect(throws: NoAnswer.self) { try first.asked.read(kAXSubroleAttribute) }
    }

    /// Everything in the window of a person would stay in memory otherwise.
    @Test func nothingStaysAfterALook() throws {
        let things = Things(rows: 2)
        weak var kept: Answers?
        do {
            let answers = Answers()
            kept = answers
            var reader = WindowReader(isHidden: { _ in false })
            let window = answers.keeping(Element(AskedNode(node: things.window, app: Asked())))
            try reader.read(window, isPage: false, until: .distantFuture)
            #expect(reader.parts > 10)
        }
        #expect(kept == nil)
    }

    /// Each question to such an app takes 0.4 seconds, and the whole look has 2.
    @Test func aSilentAppIsAskedNoMoreThanBefore() throws {
        let things = Things(rows: 2), app = Asked()
        for node in [things.send, things.window] {
            node.silent = [kAXRoleAttribute, kAXSubroleAttribute, kAXChildrenAttribute, kAXParentAttribute]
        }
        let asking = { (node: FakeNode) in Element(AskedNode(node: node, app: app, answersMany: false)) }
        #expect(WindowReader.look(asking(things.window), control: asking(things.send)).end == .noAnswer)
        #expect(app.questions == 2)  // one in each try
        #expect(throws: NoAnswer.self) { try ItemWords.around(asking(things.send), until: .distantFuture, isHidden: { _ in false }) }
        #expect(app.questions == 3)
    }

    /// Among nine answers, one can be an error. Asking for it alone would give the same error, and take time.
    @Test func anErrorAmongManyAnswersLeavesTheWindowUnread() {
        let things = Things(rows: 2), app = Asked()
        things.note.silent = [kAXSubroleAttribute]
        let look = WindowReader.look(Element(AskedNode(node: things.window, app: app)))
        #expect(look.context == nil)
        #expect(look.end == .noAnswer)
        #expect(app.of(things.note, kAXSubroleAttribute) == 2)  // once in each try
        #expect(app.of(things.note, kAXValueAttribute) == 0)
    }

    /// Such an app may take long to say no each time.
    @Test func anAppThatDoesNotAnswerManyThingsAtOnceIsAskedForThatOnce() throws {
        let things = Things(rows: 2), app = Asked()
        let look = WindowReader.look(Element(AskedNode(node: things.window, app: app, answersMany: false)))
        #expect(look.context == WindowReader.context(Element(things.window)))
        #expect(app.of(things.note, "many at once") == 1)
        #expect(Self.askedAgain(app) == [])
    }

    /// A page of another process can be in the window, and the person can have hidden that app.
    @Test func aHiddenAppInTheWindowIsStillSeen() {
        let things = Things(rows: 2)
        things.note.owner = Owner(name: "Bank", bundle: "com.example.bank", isMaximus: false)
        let look = WindowReader.look(Element(AskedNode(node: things.window, app: Asked())), isHidden: { $0?.bundle == "com.example.bank" })
        #expect(look.context == nil)
    }

    /// This process and one that is gone. macOS knows the process of a control without asking its app.
    @Test func whoseAControlIsStaysTrue() throws {
        let answers = Answers()
        let own = answers.keeping(Element(AXUIElementCreateApplication(getpid())))
        #expect(own.node.owner?.isMaximus == true)
        #expect(own.node.owner?.process == getpid())
        let gone = answers.keeping(Element(AXUIElementCreateApplication(99_999_999)))
        #expect(gone.node.owner?.bundle == nil)
        #expect(gone.node.owner?.isMaximus == false)
    }

    @Test func theAppOfAProcessIsLookedUpOnce() {
        let answers = Answers()
        var lookedUp: [pid_t] = []
        let find = { (process: pid_t) -> Owner in
            lookedUp.append(process)
            return Owner(name: "App \(process)", bundle: nil, isMaximus: false, process: process)
        }
        let names = [7, 7, 8, 7, 8].map { answers.owner(of: $0, find: find).name }
        #expect(names == ["App 7", "App 7", "App 8", "App 7", "App 8"])
        #expect(lookedUp == [7, 8])
    }
}
