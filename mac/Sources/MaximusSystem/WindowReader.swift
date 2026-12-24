import ApplicationServices
import Foundation
import MaximusKit

/// Reads what an approval should say about the window the control is in: its fields, choices, addresses and file names,
/// and all the text of a web page or a dialog.
struct WindowReader {
    /// Every list says this, because some apps show a recipient or an amount in a way that cannot be told apart.
    static let reminder = Detail(
        "Also check",
        "The window itself. Maximus lists fields, choices, addresses, file names and the text of pages and dialogs, and can miss others")

    /// `isComplete` is false if something about the control itself could not be read.
    static func context(_ window: Element, isComplete: Bool = true, isHidden: @escaping (Owner?) -> Bool = { _ in false }) -> [Detail] {
        var reader = WindowReader(isComplete: isComplete, isHidden: isHidden)
        guard !window.node.isSecureInputOn, reader.read(window.wholeWindow) else { return [.notAllRead] }
        let found = reader.found + reader.lists
        if !reader.isComplete { return [.notAllRead] + found + [reminder] }
        return found.isEmpty ? [] : found + [reminder]
    }

    private var isComplete: Bool
    private let isHidden: (Owner?) -> Bool
    private var found: [Detail] = []
    private var text: [String] = []
    private var ticked: [String] = []
    private var unticked: [String] = []
    private var length = 0

    private init(isComplete: Bool, isHidden: @escaping (Owner?) -> Bool) {
        self.isComplete = isComplete
        self.isHidden = isHidden
    }

    /// Each as one entry, because the core lets nobody approve more than 200.
    private var lists: [Detail] {
        [("Ticked", ticked), ("Not ticked", unticked), ("Text", text)].compactMap { name, lines in
            lines.isEmpty ? nil : Detail(name, lines.joined(separator: "\n"))
        }
    }

    private struct Part {
        let element: Element
        /// Inside a web page or a dialog, where any words can matter.
        var isPage: Bool
        /// The text of the field around it, which is already listed.
        var listed = ""
    }

    /// From top to bottom, as a person reads. False when it took too long: how far it got differs each time, and a card
    /// that keeps changing can never be answered.
    private mutating func read(_ window: Element) -> Bool {
        let deadline = Date().addingTimeInterval(1.2)
        var waiting = [Part(element: window, isPage: false)]
        var count = 0
        while let part = waiting.popLast() {
            guard Date() < deadline else { return false }
            count += 1
            // Already more than the core lets anyone approve, so it refuses.
            if length > Self.longest { return true }
            guard count <= 4000 else {
                isComplete = false
                return true
            }
            waiting += read(part).reversed()
        }
        return true
    }

    /// Lists one part, and gives the ones inside it that are still to be read.
    private mutating func read(_ part: Part) -> [Part] {
        let element = part.element
        guard !isHidden(element.node.owner) else {
            isComplete = false
            return []
        }
        do {
            let role = try element.read(kAXRoleAttribute) as? String ?? ""
            var inside = part
            inside.isPage = try part.isPage || Self.isPage(element, role)
            guard try list(element, role, &inside) else { return [] }
            guard let children = try element.read(kAXChildrenAttribute) else {
                if inside.isPage { try addText(element, role, inside.listed) }
                return []
            }
            guard let children = children as? [Element] else { throw NoAnswer() }
            if inside.isPage {
                if children.isEmpty || role == "AXStaticText" {
                    try addText(element, role, inside.listed)
                } else {
                    // A button can hold only a picture. The words inside it are often the same, so they are not repeated.
                    let own = try [element.text(kAXTitleAttribute) ?? element.text(kAXDescriptionAttribute), element.text(kAXValueAttribute)]
                    for words in own.compactMap({ $0 }) where !inside.listed.contains(words) {
                        addText(words)
                        inside.listed += "\n" + words
                    }
                }
            }
            return children.map { Part(element: $0, isPage: inside.isPage, listed: inside.listed) }
        } catch {
            isComplete = false
            return []
        }
    }

    private static func isPage(_ element: Element, _ role: String) throws -> Bool {
        if ["AXWebArea", "AXSheet", "AXPopover", "AXDialog"].contains(role) { return true }
        return try role == "AXWindow" && (element.read(kAXSubroleAttribute) as? String)?.contains("Dialog") == true
    }

    /// False when what is inside does not matter any more.
    private mutating func list(_ element: Element, _ role: String, _ part: inout Part) throws -> Bool {
        switch role {
        case "AXTextField", "AXTextArea", "AXComboBox":
            // An error here is not a no: the field could hold a password.
            if try element.read(kAXSubroleAttribute) as? String == "AXSecureTextField" {
                add(Detail(name(element, or: "Password"), "Not shown, because it is a password field"))
                return false
            }
            let value = try words(element) ?? ""
            guard !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return true }
            let label = name(element, or: "Text")
            add(Detail(label == value ? "Text" : label, Self.shortened(value)))
            part.listed += "\n\(label)\n\(value)"
        case "AXPopUpButton", "AXSlider", "AXIncrementor", "AXDateField", "AXTimeField", "AXDateTimeArea", "AXColorWell":
            if let value = try words(element), !value.isEmpty { add(Detail(name(element, or: "Chosen"), Self.shortened(value))) }
            return false
        case "AXCheckBox", "AXRadioButton":
            // A tab is a radio button too.
            guard try element.read(kAXSubroleAttribute) as? String != "AXTabButton" else { return true }
            let state = try words(element)
            let label = name(element, or: "One without a name")
            if state == nil { isComplete = false }
            if state == "0" {
                if role == "AXCheckBox" { unticked.append(label) }
            } else {
                ticked.append(state == "2" ? "\(label) (partly)" : label)
            }
            length += label.count
            return false
        case _ where Roles.parts.contains(role) || Roles.pressable.contains(role):
            let label = try element.readLabel()
            // An address first: `priya@example.com` could also be the name of a file.
            if Self.isAddress(label) {
                add(Detail("Address here", label))
            } else if Self.isFileName(label) {
                add(Detail("File named here", label))
            }
        default: break
        }
        return true
    }

    private mutating func addText(_ element: Element, _ role: String, _ listed: String) throws {
        let label = try element.readLabel()
        // The name can differ from what is shown: a page can call "$9,000" just "amount".
        let shown = try element.text(kAXValueAttribute) ?? ""
        for words in label == shown ? [label] : [label, shown] where !words.isEmpty && !listed.contains(words) { addText(words) }
    }

    private mutating func addText(_ words: String) {
        text.append(Self.shortened(words))
        length += words.count
    }

    private mutating func add(_ detail: Detail) {
        found.append(detail)
        length += detail.value.count
    }

    /// A field without its name is still shown, but then not everything was read.
    private mutating func name(_ element: Element, or other: String) -> String {
        do {
            let label = try element.readLabel()
            return label.isEmpty ? other : label
        } catch {
            isComplete = false
            return other
        }
    }

    /// What a control holds, in words.
    private mutating func words(_ element: Element) throws -> String? {
        switch try element.read(kAXValueAttribute) {
        case nil: return nil
        case let text as String: return text
        case let date as Date: return date.formatted(.iso8601)
        case let number as NSNumber: return number.stringValue
        default:
            isComplete = false
            return nil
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

    /// The core refuses to ask about more than 200,000 characters, because nobody could review them. Text is only cut
    /// beyond that, so a cut text is never approved.
    static let longest = 250_000

    static func shortened(_ text: String) -> String { text.count <= longest ? text : String(text.prefix(longest)) }
}
