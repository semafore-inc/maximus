import Foundation

public enum ContractError: Error, Equatable {
    case notJSON
    case missing(String)
    case unknownKind(String)
    case outOfRange(String)
}

public enum ActionKind: String, Sendable, CaseIterable {
    case point, highlight, circle, arrow, note, clear
    case click, doubleClick = "double_click", rightClick = "right_click"
    case drag, scroll, type, key, openApp = "open_app"

    /// Only shows something. Touches no app.
    public var isDrawing: Bool {
        switch self {
        case .point, .highlight, .circle, .arrow, .note, .clear: true
        default: false
        }
    }
}

public struct Target: Sendable, Hashable {
    public var label: String
    public var role: String
    public init(label: String, role: String) {
        self.label = label
        self.role = role
    }

    init?(_ json: JSONValue?) {
        guard let json, json.object != nil else { return nil }
        self.init(label: json["label"]?.string ?? "", role: json["role"]?.string ?? "")
    }

    public var json: JSONValue { ["label": .string(label), "role": .string(role)] }
}

/// A point from 0 to 1000 across the display a picture shows.
public struct ScreenPoint: Sendable, Hashable {
    public var x: Double
    public var y: Double
    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }
}

/// One proposed step, `maximus.action` in the contract. Unknown fields are kept in `json`; unknown kinds are refused.
public struct Action: Sendable, Hashable, Identifiable {
    public let json: JSONValue
    public let id: String
    public let kind: ActionKind
    public let epoch: Int
    public let task: String
    public let rev: Int
    public let frame: Int
    public let display: Int
    public let point: ScreenPoint?
    public let end: ScreenPoint?
    public let size: ScreenPoint?
    public let target: Target?
    public let text: String?
    public let keys: [String]
    public let app: String?
    public let scroll: ScreenPoint
    public let ids: [String]?
    public let fromPartial: Bool

    public init(_ json: JSONValue) throws {
        func whole(_ key: String) throws -> Int {
            guard let value = json[key]?.int else { throw ContractError.missing(key) }
            return value
        }
        func pair(_ x: String, _ y: String, limited: Bool = true) throws -> ScreenPoint? {
            guard let xValue = json[x]?.number, let yValue = json[y]?.number else { return nil }
            if limited, !(0...1000).contains(xValue) || !(0...1000).contains(yValue) {
                throw ContractError.outOfRange(x)
            }
            return ScreenPoint(x: xValue, y: yValue)
        }
        guard json.object != nil else { throw ContractError.notJSON }
        guard let kindName = json["kind"]?.string else { throw ContractError.missing("kind") }
        guard let kind = ActionKind(rawValue: kindName) else { throw ContractError.unknownKind(kindName) }
        guard let id = json["id"]?.string, !id.isEmpty else { throw ContractError.missing("id") }
        guard let task = json["task"]?.string else { throw ContractError.missing("task") }

        self.json = json
        self.id = id
        self.kind = kind
        self.task = task
        epoch = try whole("epoch")
        rev = try whole("rev")
        frame = try whole("frame")
        display = json["display"]?.int ?? 1
        point = try pair("x", "y")
        end = try pair("x2", "y2")
        size = try pair("w", "h")
        scroll = try pair("dx", "dy", limited: false) ?? ScreenPoint(x: 0, y: 0)
        target = Target(json["target"])
        text = json["text"]?.string
        keys = json["keys"]?.array?.compactMap(\.string) ?? []
        app = json["app"]?.string
        ids = json["ids"]?.array?.compactMap(\.string)
        fromPartial = json["from_partial"]?.bool ?? false
        try checkFields()
    }

    private func checkFields() throws {
        switch kind {
        case .point, .highlight, .circle, .click, .doubleClick, .rightClick, .scroll:
            guard point != nil else { throw ContractError.missing("x") }
        case .arrow, .drag:
            guard point != nil else { throw ContractError.missing("x") }
            guard end != nil else { throw ContractError.missing("x2") }
        case .note, .type:
            guard text != nil else { throw ContractError.missing("text") }
        case .key:
            guard !keys.isEmpty else { throw ContractError.missing("keys") }
        case .openApp:
            guard app?.isEmpty == false else { throw ContractError.missing("app") }
        case .clear:
            break
        }
    }
}

/// One real control, as Accessibility describes it.
public struct Place: Sendable, Hashable {
    public var found: Bool
    public var label = ""
    /// Its other names, such as a placeholder or a help text. Never what it holds.
    public var names: [String] = []
    /// Plain lower-case words, such as `button` or `text field`.
    public var role = ""
    /// Whether it hides what is typed. Nothing when the app did not say, which the core treats as a yes.
    public var secure: Bool?
    public var app = ""
    public var bundle: String?
    /// It belongs to Maximus itself.
    public var own = false

    public init(
        found: Bool, label: String = "", names: [String] = [], role: String = "", secure: Bool? = false, app: String = "",
        bundle: String? = nil, own: Bool = false
    ) {
        self.found = found
        self.label = label
        self.names = names
        self.role = role
        self.secure = secure
        self.app = app
        self.bundle = bundle
        self.own = own
    }

    /// Not found, and secret: the core touches nothing like that, not even with a key.
    public static let hidden = Place(found: false, secure: true)

    var fields: [String: JSONValue?] {
        [
            "found": .bool(found), "label": .string(label), "role": .string(role), "secure": secure.map(JSONValue.bool),
            "app": .string(app), "bundle": bundle.map(JSONValue.string), "own": own ? true : nil,
            "names": names.isEmpty ? nil : .array(names.map(JSONValue.string)),
        ]
    }
}

/// Which control it was, apart from what it says about itself. Another button can have the same words. Never sent anywhere.
public struct ControlIdentity: Hashable, @unchecked Sendable {
    public let process: Int32
    /// The app that owns its window, when that is another process.
    public let windowProcess: Int32?
    /// Nothing when only the app is known, because no control in it has the keyboard.
    private let element: AnyHashable?

    /// `element` must be something that never changes, such as a reference to a control in another app.
    public init(process: Int32, windowProcess: Int32? = nil, element: AnyHashable?) {
        self.process = process
        self.windowProcess = windowProcess
        self.element = element
    }

    public var processes: [Int32] { [process] + [windowProcess].compactMap { $0 } }
}

/// What the app read just before an action: the control, and what an approval should say about it.
public struct ScrollReading: Sendable, Hashable {
    public var identity: ControlIdentity
    public var vertical: Double?
    public var horizontal: Double?
    public init(identity: ControlIdentity, vertical: Double? = nil, horizontal: Double? = nil) {
        self.identity = identity
        self.vertical = vertical
        self.horizontal = horizontal
    }
}

public struct ControlReading: Sendable, Hashable {
    public var at: Place
    /// Where a drag would end.
    public var to: Place?
    /// The window's title.
    public var window: String?
    /// True only for a part of the browser itself, such as the address bar. Nothing when that is not certain.
    public var browserUI: Bool?
    /// What the control holds now. Never read from a field that hides what is typed.
    public var value: String?
    /// The field said that it holds nothing. `value` alone does not tell that from a field that did not answer. Never told to
    /// the core.
    public var isEmptyField = false
    /// A checkbox or radio button state, never its label or content.
    public var state: String?
    /// Normalized scrollbar positions and the identity of their scroll area. Kept on the device.
    public var scroll: ScrollReading?
    /// Where the app is that would open. Kept here so that exactly this one opens; the core is told its bundle.
    public var appURL: URL?
    /// The very control, and the one at the end of a drag.
    public var identity: ControlIdentity?
    public var endIdentity: ControlIdentity?
    /// The window could not be read to its end. A card then says so first.
    public var isIncomplete = false
    /// From the window: for a message, its recipient, subject, attachments and words.
    public var context: [Detail]
    /// What is right around the control, such as the files that go out with a message. Empty if nothing is there, and
    /// missing if it could not be read. The core never shows it.
    public var around: [Detail]?
    /// The window was not read, because most clicks on such a control need no yes. If this one does, it is read then.
    public var skippedWindow = false
    /// Where the field is that has the keyboard, on the whole desktop and from the top left. Only for the bar, which must not
    /// lie over it. Never told to the core.
    public var field: CGRect?

    public init(
        at: Place, to: Place? = nil, window: String? = nil, value: String? = nil, browserUI: Bool? = nil,
        appURL: URL? = nil, identity: ControlIdentity? = nil, endIdentity: ControlIdentity? = nil, context: [Detail] = []
    ) {
        self.identity = identity
        self.endIdentity = endIdentity
        self.appURL = appURL
        self.browserUI = browserUI
        self.value = value
        self.at = at
        self.to = to
        self.window = window
        self.context = context
    }

    /// Nothing could be read, so nothing is known about it either.
    public static let nothing = ControlReading(at: Place(found: false, secure: nil))

    /// An app that the person hid. Nothing about it is told, and the core refuses everything that would reach it.
    public static let hidden = ControlReading(at: .hidden)

    /// What a card can show. The rest makes no other card.
    var shown: ControlReading {
        var reading = self
        (reading.around, reading.isEmptyField) = (nil, false)
        return reading
    }

    /// The same control, as if nothing around it could be read.
    var withoutWindow: ControlReading {
        var reading = self
        (reading.window, reading.value, reading.context, reading.around, reading.isIncomplete, reading.field) = (nil, nil, [], nil, true, nil)
        reading.isEmptyField = false
        return reading
    }

    /// `names` gives the two controls names that say nothing about them. See `ControlNames`.
    func json(_ names: ReadingNames) -> [String: JSONValue?] {
        at.fields.merging([
            "element": .string(names.element), "incomplete": isIncomplete ? true : nil,
            "to": to.map { .fields($0.fields.merging(["element": .string(names.end)]) { $1 }) }, "window": window.map(JSONValue.string),
            "value": value.map(JSONValue.string), "browser_ui": browserUI.map(JSONValue.bool),
            "around": around.map { .array($0.map(\.json)) }, "context": context.isEmpty ? nil : .array(context.map(\.json)),
        ]) { $1 }
    }
}

/// What the core knows the two controls of a step by.
public struct ReadingNames: Sendable, Equatable {
    public var element = ""
    /// The control at the end of a drag.
    public var end = ""
    public init(element: String = "", end: String = "") {
        self.element = element
        self.end = end
    }
}

public struct Detail: Sendable, Hashable {
    public var name: String
    public var value: String
    public init(_ name: String, _ value: String) {
        self.name = name
        self.value = value
    }

    /// Goes first when there is more than fits on a card. `code` changes with every letter of the whole text, so the core
    /// asks again after any change, also in the part that is not shown.
    public static func notShown(_ hidden: Int, of all: Int, code: String) -> Detail {
        Detail(
            "Not shown",
            "\(hidden) of \(all) characters do not fit here. Read them in the window itself before you say yes. Code of the whole text: \(code)")
    }
    private static let notShownWords =
        "^[0-9]+ of [0-9]+ characters do not fit here\\. Read them in the window itself before you say yes\\. Code of the whole text: [0-9a-f]{64}$"

    /// Word for word as the core says them. A name alone is not enough: a page could call a field "Careful".
    private static let warnings: Set<Detail> = [
        Detail("Not read", "What this would affect could not be read. Look at it first."),
        Detail("Careful", "This may already have happened. Look before you say yes."),
    ]
    /// Shown at the top of an approval, above everything else.
    public var isWarning: Bool {
        Self.warnings.contains(self) || (name == "Not shown" && value.range(of: Self.notShownWords, options: .regularExpression) != nil)
    }

    init?(_ json: JSONValue) {
        guard let name = json["name"]?.string, let value = json["value"]?.string else { return nil }
        self.init(name, value)
    }

    public var json: JSONValue { ["name": .string(name), "value": .string(value)] }
}

/// What came of carrying out one action.
public enum Outcome: Sendable, Equatable {
    case done
    /// Nothing was carried out.
    case failed(String)
    /// Stop, a takeover or a lost connection ended it. `partial` is true if some of it had already happened.
    case cut(partial: Bool)

    var json: [String: JSONValue?] {
        switch self {
        case .done: ["ok": true]
        case .failed(let reason): ["ok": false, "reason": .string(reason)]
        case .cut(let partial): ["ok": false, "reason": "cut_off", "partial": .bool(partial)]
        }
    }
}
