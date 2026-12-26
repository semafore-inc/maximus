import ApplicationServices
import Foundation
import MaximusKit
import os

private let log = Logger(subsystem: "inc.semafore.maximus", category: "reading")

/// Reads what an approval should say about the window the control is in: its fields, choices and selected rows, and all
/// its text. Leaving some of it out could leave out the name of what a yes is for.
struct WindowReader {
    /// Every list says this, because some apps show a recipient or an amount in a way that cannot be told apart.
    static let reminder = Detail(
        "Also check",
        "The window itself. Maximus lists the fields, choices and text that the app tells macOS about, and can miss others")

    static let fileName = "File named here"

    /// For a part of a menu. A menu can also be about something else, such as an icon on the desktop.
    static let menuNote = Detail("From a menu", "What this is for is not certain. This is the window that the app has in front")

    /// What one reading gave, for the approval and for "Try each part".
    struct Look {
        var context: [Detail]?
        var parts = 0
        var end = WindowLook.End.noAnswer
    }

    /// Everything, or nothing at all. Half a list could leave out the very thing that matters.
    /// `value` is what the control itself holds, which may be too long to show. The words around `control` come first.
    static func context(
        _ window: Element, control: Element? = nil, value: String? = nil, within seconds: TimeInterval = longestLook,
        isHidden: @escaping (Owner?) -> Bool = { _ in false }
    ) -> [Detail]? {
        look(window, control: control, value: value, within: seconds, isHidden: isHidden).context
    }

    static func look(
        _ window: Element, control: Element? = nil, value: String? = nil, within seconds: TimeInterval = longestLook,
        isHidden: @escaping (Owner?) -> Bool = { _ in false }
    ) -> Look {
        let start = Date(), deadline = start.addingTimeInterval(seconds)
        var look = Look()
        // A page can change while it is read, so there is a second try if the first one failed quickly.
        for _ in 0..<2 {
            guard !window.node.isSecureInputOn else { return Look(parts: look.parts, end: .password) }
            var reader = WindowReader(isHidden: isHidden)
            let answers = Answers()
            let (window, control) = (answers.keeping(window), control.map(answers.keeping))
            do {
                let item = try control.map { try ItemWords.of($0, until: deadline, isHidden: isHidden) } ?? []
                let note = try control?.isInMenu() == true ? [menuNote] : []
                try reader.read(window.wholeWindow(), isPage: false, until: deadline)
                return Look(context: reader.card(note + item, value), parts: reader.parts, end: .whole)
            } catch {
                look = Look(parts: reader.parts, end: error is TooLong ? .tooLong : error is TooMuch ? .tooMuch : .noAnswer)
                // Without this, nobody can find out why a step was left to the person. It holds nothing of what is on the screen.
                let why = (error as? NoAnswer)?.why ?? "\(type(of: error))"
                let (last, parts, ms) = (reader.last, reader.parts, Int(Date().timeIntervalSince(start) * 1000))
                log.notice("a window was not read to its end: \(why, privacy: .public) at \(last, privacy: .public), part \(parts), \(ms) ms")
            }
        }
        return look
    }

    /// For the top of the card. A long text is only shown once, further down, and only the window tells what is selected.
    func details(textAs name: String) -> [Detail] {
        var short = self
        short.text = text.filter { $0.count < 500 }
        return found.filter { $0.value.count < 500 } + short.lists.map { Detail($0.name == "Text" ? name : $0.name, $0.value) }
    }

    /// Everything that was read, and no hint for a person.
    var entries: [Detail] { found + lists }

    private func card(_ first: [Detail], _ value: String?) -> [Detail] {
        // What is selected comes before the fields, because the end of a long card is cut off.
        let chosen = selected.isEmpty ? [] : [Detail("Selected", selected.joined(separator: "\n"))]
        let all = first + chosen + found + lists
        return CardText.fitted(all.isEmpty ? [] : all + [Self.reminder], value: value)
    }

    private let isHidden: (Owner?) -> Bool
    private var found: [Detail] = []
    private(set) var text: [String] = []
    /// Outside pages and dialogs, so that the text above stays easy to read.
    private var names: [String] = []
    private var selected: [String] = []
    /// Some of the text is not only the name of a button, or what the control itself says.
    private(set) var hasOwnWords = false
    private(set) var parts = 0
    private var ticked: [String] = []
    private var unticked: [String] = []
    private var unknown: [String] = []
    private var length = 0
    /// The role of the part that was read last.
    private(set) var last = ""

    /// The control that `ItemWords` looks around, and that long lists beside it are not part of.
    private let item: Element?

    init(isHidden: @escaping (Owner?) -> Bool, item: Element? = nil) { (self.isHidden, self.item) = (isHidden, item) }

    /// Each as one entry, because the core lets nobody approve more than 200.
    private var lists: [Detail] {
        [
            ("State not told", unknown), ("Ticked", ticked), ("Not ticked", unticked), ("Text", text),
            ("Buttons and areas", names),
        ].compactMap { name, lines in
            lines.isEmpty ? nil : Detail(name, lines.joined(separator: "\n"))
        }
    }

    private struct Part {
        var element: Element
        /// Inside a web page or a dialog, where buttons are listed in between the words.
        var isPage: Bool
        /// Inside something that is pressed.
        var isInButton = false
        var isInList = false
        var isSelected = false
        /// Where it stands in its list, from 1, such as "2.3" for the third cell of the second row.
        var place = ""
        /// The text of the field around it, which is already listed.
        var fieldText = ""
        /// The names around it that are already listed.
        var listed: Set<String> = []

        func has(_ words: String) -> Bool { listed.contains(words) || fieldText.contains(words) }
    }

    /// Nobody would look through more, and it would take too long to read it again every second.
    static let mostParts = 20_000
    /// The core waits 5 seconds for the whole look.
    static let longestLook: TimeInterval = 2
    private static let mostBytes = 10_000_000

    /// From top to bottom, as a person reads. An error if that takes too long.
    mutating func read(_ whole: Element, isPage: Bool, most: Int = mostParts, until deadline: Date) throws {
        var waiting = [Part(element: whole, isPage: isPage)]
        while let part = waiting.popLast() {
            parts += 1
            guard parts <= most else { throw TooMuch() }
            waiting += try read(part).reversed()
            guard length <= Self.mostBytes else { throw TooMuch() }
            guard Date() < deadline else { throw TooLong() }
        }
    }

    /// Lists one part, and gives the ones inside it that are still to be read.
    private mutating func read(_ part: Part) throws -> [Part] {
        let element = part.element.asked
        guard !isHidden(element.node.owner) else { throw NoAnswer() }
        let role = try element.read(kAXRoleAttribute) as? String ?? ""
        last = role
        if let item, part.element.node.id != item.node.id, parts > 1, ItemWords.areas.contains(role) { return [] }
        var inside = part
        inside.isPage = try part.isPage || Self.isPage(element, role)
        inside.isInButton = part.isInButton || Self.buttons.contains(role) || part.element.node.id == item?.node.id
        inside.isInList = ItemWords.lists.contains(role)
        // Asked only where it can be true, because an app that does not answer leaves the whole window unread.
        if part.isInList || ["AXRow", "AXCell"].contains(role) {
            inside.isSelected = try part.isSelected || element.read(kAXSelectedAttribute) as? Bool == true
            // Two rows can have the same words.
            if inside.isSelected, !part.isSelected { selected.append("Number \(part.place)") }
        }
        guard try list(element, role, &inside) else { return [] }
        let isField = Self.fields.contains(role) && !inside.isPage
        guard let children = try element.read(kAXChildrenAttribute) else {
            if !isField { try addText(element, inside, role) }
            return []
        }
        guard let children = children as? [Element] else { throw NoAnswer() }
        if children.isEmpty || role == "AXStaticText" {
            if !isField { try addText(element, inside, role) }
        } else if !isField, role != "AXWindow" {
            // A button can hold only a picture. The words inside it are often the same, so they are not repeated.
            let name = try element.text(kAXTitleAttribute) ?? element.text(kAXDescriptionAttribute) ?? ""
            for words in try shown(element, name, role) where !inside.has(words) {
                addText(words, inside, role)
                inside.listed.insert(words)
            }
        }
        return children.enumerated().map {
            var next = inside
            next.element = $1
            if inside.isInList || role == "AXRow" { next.place += (next.place.isEmpty ? "" : ".") + "\($0 + 1)" }
            return next
        }
    }

    /// Listed with what they hold.
    private static let fields: Set<String> = ["AXTextField", "AXTextArea", "AXComboBox"]
    private static let buttons = Roles.pressable.subtracting(["AXCell", "AXRow"])
    private static let frames: Set<String> = [
        "AXWindow", "AXToolbar", "AXScrollArea", "AXScrollBar", "AXValueIndicator", "AXSplitGroup", "AXSplitter", "AXTabGroup", "AXTable",
        "AXOutline", "AXList", "AXGrid", "AXBrowser", "AXColumn", "AXProgressIndicator", "AXBusyIndicator", "AXMenuBar", "AXMenu",
    ]

    static func isPage(_ element: Element, _ role: String) throws -> Bool {
        if ["AXWebArea", "AXSheet", "AXPopover", "AXDialog"].contains(role) { return true }
        return try role == "AXWindow" && (element.read(kAXSubroleAttribute) as? String)?.contains("Dialog") == true
    }

    /// False when what is inside does not matter any more.
    private mutating func list(_ element: Element, _ role: String, _ part: inout Part) throws -> Bool {
        switch role {
        case _ where Self.fields.contains(role):
            // An error here is not a no: the field could hold a password.
            if try element.read(kAXSubroleAttribute) as? String == "AXSecureTextField" {
                add(Detail(try name(element, or: "Password"), "Not shown, because it is a password field"), part)
                return false
            }
            let value = try words(element) ?? ""
            guard !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return true }
            let label = try name(element, or: "Text")
            add(Detail(label == value ? "Text" : label, value), part)
            part.fieldText += "\n\(label)\n\(value)"
        case "AXPopUpButton", "AXSlider", "AXIncrementor", "AXDateField", "AXTimeField", "AXDateTimeArea", "AXColorWell":
            // Without a value, its name is listed like that of a button.
            guard let value = try words(element), !value.isEmpty else { return true }
            add(Detail(try name(element, or: "Chosen"), value), part)
            return false
        case "AXCheckBox", "AXRadioButton":
            // A tab is a radio button too.
            guard try element.read(kAXSubroleAttribute) as? String != "AXTabButton" else { return true }
            let state = try words(element)
            let label = try name(element, or: "One without a name")
            if state == nil {
                unknown.append(label)
            } else if state == "0" {
                if role == "AXCheckBox" { unticked.append(label) }
            } else {
                ticked.append(state == "2" ? "\(label) (partly)" : label)
            }
            if part.isSelected { selected.append(label) }
            length += label.utf8.count
            return false
        case _ where Roles.parts.contains(role) || Roles.pressable.contains(role):
            let label = try element.readLabel()
            // An address first: `priya@example.com` could also be the name of a file.
            if Self.isAddress(label) {
                add(Detail("Address here", label), part)
            } else if Self.isFileName(label) {
                add(Detail(Self.fileName, label), part)
            } else {
                return true
            }
            if !part.isPage { part.listed.insert(label) }
        default: break
        }
        return true
    }

    private mutating func addText(_ element: Element, _ part: Part, _ role: String) throws {
        for words in try shown(element, element.readLabel(), role) where !part.has(words) { addText(words, part, role) }
    }

    /// Its name and its text, which can differ: a page can call "$9,000" just "amount". Or its name with its state, such as
    /// a button that is pressed in. How far a window is scrolled does not matter.
    private func shown(_ element: Element, _ name: String, _ role: String) throws -> [String] {
        let value = try element.read(kAXValueAttribute)
        // For a heading, the number is only its level.
        if let number = value as? NSNumber, !Self.frames.contains(role), role != "AXHeading" {
            let canBeOn = Self.buttons.contains(role) && role != "AXDisclosureTriangle"
            let state = canBeOn ? [0: "off", 1: "on"][number] ?? number.stringValue : number.stringValue
            return [name.isEmpty ? number.stringValue : "\(name) (\(state))"]
        }
        let text = value as? String ?? ""
        return (name == text ? [name] : [name, text]).filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }

    private mutating func addText(_ words: String, _ part: Part, _ role: String) {
        let isOwn = !part.isInButton && !Self.frames.contains(role)
        if isOwn || part.isPage { text.append(words) } else { names.append(words) }
        if part.isSelected { selected.append(words) }
        hasOwnWords = hasOwnWords || isOwn
        length += words.utf8.count * (part.isSelected ? 2 : 1)
    }

    private mutating func add(_ detail: Detail, _ part: Part) {
        found.append(detail)
        if part.isSelected { selected.append(detail.value) }
        length += detail.value.utf8.count
    }

    private func name(_ element: Element, or other: String) throws -> String {
        let label = try element.readLabel()
        return label.isEmpty ? other : label
    }

    /// What a control holds, in words.
    private func words(_ element: Element) throws -> String? {
        switch try element.read(kAXValueAttribute) {
        case nil: return nil
        case let text as String: return text
        case let date as Date: return date.formatted(.iso8601)
        case let number as NSNumber: return number.stringValue
        default: throw NoAnswer()
        }
    }

    /// Many mail apps show each recipient as a small label of its own.
    static func isAddress(_ text: String) -> Bool {
        text.count < 200 && text.range(of: #"[^\s@<]+@[^\s@>]+\.[A-Za-z]{2,}"#, options: .regularExpression) != nil
    }

    /// An attachment is only a name on the screen, such as `chart.pdf` under its picture.
    static func isFileName(_ text: String) -> Bool {
        text.count < 200 && text.range(of: #"^[^/\n]*[^/\n.]\.[A-Za-z][A-Za-z0-9]{1,4}$"#, options: .regularExpression) != nil
    }
}
