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

/// What the app read from the real control under a point.
public struct ControlReading: Sendable, Hashable {
    public var found: Bool
    public var label: String
    public var role: String
    public var secure: Bool
    public var app: String
    /// What an approval should say, read from the window: recipient, subject, attachments.
    public var context: [Detail]

    public init(
        found: Bool, label: String = "", role: String = "", secure: Bool = false, app: String = "",
        context: [Detail] = []
    ) {
        self.found = found
        self.label = label
        self.role = role
        self.secure = secure
        self.app = app
        self.context = context
    }

    public static let nothing = ControlReading(found: false)
}

public struct Detail: Sendable, Hashable {
    public var name: String
    public var value: String
    public init(_ name: String, _ value: String) {
        self.name = name
        self.value = value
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
    case failed(String)
}
