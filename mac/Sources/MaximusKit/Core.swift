import Foundation

/// The safety core, as the C interface in contract/README.md describes it: JSON and the time in, a JSON array out.
///
/// It decides; the app only carries out its effects. `RustCore` is the only real one. Tests also use small ones that fail
/// or write down what they are told.
public protocol Core: AnyObject {
    func handle(_ eventJSON: String, nowMs: UInt64) -> String
}

public enum InputSource: String, Sendable { case mouse, key }
public enum SpeechState: String, Sendable { case started, partial, ended }

/// What the core allows to be sent of the screen, and what the person is told about it.
public struct Sending: Sendable, Equatable {
    public enum View: String, Sendable {
        case request
        /// Also before, between and during requests.
        case live
    }
    /// Nothing if no picture may be sent.
    public var view: View?
    /// Has to be shown for as long as pictures are sent.
    public var text: String?
    /// The most pictures a second in the live view.
    public var rate: Int?
    /// Why the live view does not run, although the person chose it.
    public var why: String?
    /// The app should read the names of the controls now.
    public var names = false

    public init(view: View? = nil, text: String? = nil, rate: Int? = nil, why: String? = nil, names: Bool = false) {
        (self.view, self.text, self.rate, self.why, self.names) = (view, text, rate, why, names)
    }

    /// A core that names no view, or one that is not known here, only means a request.
    init(_ json: JSONValue, on: Bool) {
        let view = on ? json["view"]?.string.flatMap(View.init) ?? .request : nil
        self.init(
            view: view, text: json["text"]?.string, rate: view == .live ? json["rate"]?.int : nil, why: json["why"]?.string,
            names: on && json["names"]?.bool == true)
    }
}

public enum CoreEvent: Sendable, Equatable {
    case task(JSONValue)
    case action(JSONValue)
    case say(JSONValue)
    case seen(JSONValue)
    case keep(JSONValue)
    /// `saved` is true once the line is in the file, and false if it could not be written or was taken out again.
    case kept(id: String, saved: Bool)
    /// Whether the person paused every picture, and whether anybody can see the screen.
    case screen(paused: Bool, available: Bool)
    /// `check` is the number of the look this answers, so that an old reading never passes for a new one. `front` is the app
    /// in front at that look.
    /// `moved` says whether the spot looks different from the picture that the step was based on, if that is known.
    case targetChecked(
        id: String, check: Int? = nil, ControlReading, ReadingNames = ReadingNames(), front: String? = nil, moved: Bool? = nil)
    /// Where the person's own pointer is, or nothing over an app that they hid.
    case pointer(ScreenPoint?, display: Int)
    /// `frame` is the last picture that was taken before the step's input ended, and for keys and text before the last key went
    /// down. Only a later one shows what the step did.
    case performed(id: String, Outcome, frame: Int? = nil)
    /// `app` is the one that was in front when the picture was taken, if that is known and it was not Maximus.
    case frame(Int, display: Int, app: String? = nil)
    /// Every control that this picture shows. The core decides whether the server gets them.
    case names(frame: Int, [ListedControl])
    case userInput(InputSource)
    /// `isCut` goes with the end: the speech broke off, and nobody heard how it would have gone on.
    /// `isUnsure` goes with the end too: the app does not know yet, and tells it with `speechComplete`.
    case speech(SpeechState, isCut: Bool = false, isUnsure: Bool = false)
    /// About the speech that ended last, also if somebody speaks again by now.
    case speechComplete(isCut: Bool)
    case typed(String)
    case stop, resume, escape
    case approval(id: String, digest: String, yes: Bool)
    /// `to` is what the person calls the place that this connection leads to.
    case connection(up: Bool, resume: JSONValue? = nil, to: String? = nil)
    case ready(JSONValue)
    case settings(JSONValue)
    case clearMemory
    case tick

    public var json: JSONValue {
        switch self {
        case .task(let message): ["event": "task", "message": message]
        case .action(let message): ["event": "action", "message": message]
        case .say(let message): ["event": "say", "message": message]
        case .seen(let message): ["event": "seen", "message": message]
        case .keep(let message): ["event": "keep", "message": message]
        case .kept(let id, let saved): ["event": "kept", "id": .string(id), "saved": .bool(saved)]
        case .screen(let paused, let available): ["event": "screen", "paused": .bool(paused), "available": .bool(available)]
        case .targetChecked(let id, let check, let reading, let names, let front, let moved):
            .fields(reading.json(names).merging([
                "event": "target_checked", "id": .string(id), "check": check.map { .number(Double($0)) }, "front": front.map(JSONValue.string),
                "moved": moved.map(JSONValue.bool),
            ]) { $1 })
        case .pointer(let point, let display):
            .fields([
                "event": "pointer", "display": .number(Double(display)), "x": point.map { .number($0.x.rounded()) },
                "y": point.map { .number($0.y.rounded()) },
            ])
        case .performed(let id, let outcome, let frame):
            .fields(outcome.json.merging([
                "event": "performed", "id": .string(id), "frame": frame.map { .number(Double($0)) },
            ]) { $1 })
        case .frame(let frame, let display, let app):
            .fields([
                "event": "frame", "frame": .number(Double(frame)), "display": .number(Double(display)), "app": app.map(JSONValue.string),
            ])
        case .names(let frame, let controls):
            ["event": "names", "frame": .number(Double(frame)), "complete": true, "controls": .array(controls.map(\.json))]
        case .userInput(let source): ["event": "user_input", "source": .string(source.rawValue)]
        case .speech(let state, let isCut, let isUnsure):
            .fields(["event": "speech", "state": .string(state.rawValue), "cut": isCut ? true : nil, "unsure": isUnsure ? true : nil])
        case .speechComplete(let isCut): ["event": "speech", "state": "complete", "cut": .bool(isCut)]
        case .typed(let text): ["event": "typed", "text": .string(text)]
        case .stop: ["event": "stop"]
        case .resume: ["event": "resume"]
        case .escape: ["event": "escape"]
        case .approval(let id, let digest, let yes):
            ["event": "approval", "approval": .string(id), "digest": .string(digest), "yes": .bool(yes)]
        case .connection(let up, let resume, let to):
            .fields(["event": "connection", "up": .bool(up), "resume": resume, "to": to.map { .string($0) }])
        case .ready(let message): ["event": "ready", "message": message]
        case .settings(let settings): ["event": "settings", "settings": settings]
        case .clearMemory: ["event": "clear_memory"]
        case .tick: ["event": "tick"]
        }
    }
}

public enum BarState: String, Sendable, CaseIterable {
    case idle, listening, working, review, paused, offline
    /// The core failed inside. Only a new core and a new connection can go on.
    case failed
}

public struct Approval: Sendable, Equatable, Identifiable {
    public let id: String
    public let digest: String
    /// The whole question in one sentence, such as `Send “Hi” to Mom in WhatsApp?`.
    public let summary: String
    /// At most three, for what the sentence cannot say, such as a file that goes out as well.
    public let lines: [Detail]
    /// The same as long as the question is about the same, also in what its words had to cut. Empty if the core does not say.
    public let about: String
    /// All that was read of the window. The card shows it only to a person who asks for it.
    public let details: [Detail]
    /// The details, a part at a time: warnings first, and the rest in the core's order.
    public let parts: [[PartRow]]
    /// Why it asks although the server says that the person asked for just this message. One word, and only for the log.
    public let notAsRequested: String?
    /// It is no step, but a line for the lasting memory.
    public let isAboutMemory: Bool
    public init(
        id: String, digest: String, summary: String, lines: [Detail] = [], about: String = "", details: [Detail], notAsRequested: String? = nil,
        isAboutMemory: Bool = false
    ) {
        self.isAboutMemory = isAboutMemory
        self.notAsRequested = notAsRequested
        self.id = id
        self.digest = digest
        self.summary = summary
        self.lines = Array(lines.prefix(Self.mostLines))
        self.about = about
        self.details = details
        parts = TextParts.cut(details.filter(\.isWarning) + details.filter { !$0.isWarning })
    }
    static let mostLines = 3

    /// For someone who hears the question instead of reading it.
    public var spoken: String {
        guard !lines.isEmpty else { return summary }
        return "\(summary) \(lines.map { "\($0.name): \($0.value)" }.joined(separator: ". "))"
    }

    /// A yes to one would mean a yes to the other, although something else in the window changed.
    func asksTheSame(as other: Self) -> Bool { !about.isEmpty && (about, summary, lines) == (other.about, other.summary, other.lines) }
}

public struct TargetCheck: Sendable, Equatable, Identifiable {
    public let id: String
    public let display: Int
    /// Missing for typing and keys, which go to the focused control.
    public let point: ScreenPoint?
    /// Where a drag would end.
    public let end: ScreenPoint?
    public let target: Target?
    /// Counts the looks. It goes back with the answer.
    public let check: Int?
    /// The picture that the step was based on.
    public let frame: Int?
    /// For `open_app`: which app would open under this name. Nothing is opened by looking.
    public let app: String?
    /// The step needs a yes, so the window has to be read whatever the control is.
    public var needsWindow = false
    public init(
        id: String, display: Int, point: ScreenPoint?, end: ScreenPoint? = nil, target: Target?, check: Int? = nil,
        frame: Int? = nil, app: String? = nil
    ) {
        self.frame = frame
        self.app = app
        self.check = check
        self.end = end
        self.id = id
        self.display = display
        self.point = point
        self.target = target
    }
}

public enum CoreEffect: Sendable, Equatable {
    case checkTarget(TargetCheck)
    case perform(id: String, Action)
    case draw(Action)
    case clear(ids: [String]?)
    case releaseAll
    case approvalShow(Approval)
    case approvalHide(id: String)
    case bar(BarState, text: String)
    case say(String)
    case capture(Sending)
    case send(track: String, payload: JSONValue)
    case wake(atMs: UInt64)
    case epoch(Int)
    /// Write this line of the lasting memory into the file, and show it with Undo.
    case keep(id: String, text: String)
    case keepUndo(id: String)

    public init(_ json: JSONValue) throws {
        func need(_ key: String) throws -> String {
            guard let value = json[key]?.string else { throw ContractError.missing(key) }
            return value
        }
        func action() throws -> Action {
            guard let value = json["action"] else { throw ContractError.missing("action") }
            return try Action(value)
        }
        switch try need("effect") {
        case "check_target":
            func point(_ x: String, _ y: String) -> ScreenPoint? {
                guard let x = json[x]?.number, let y = json[y]?.number else { return nil }
                return ScreenPoint(x: x, y: y)
            }
            self = .checkTarget(
                TargetCheck(
                    id: try need("id"), display: json["display"]?.int ?? 1, point: point("x", "y"),
                    end: point("x2", "y2"), target: Target(json["target"]), check: json["check"]?.int,
                    frame: json["frame"]?.int, app: json["app"]?.string
                ))
        case "perform": self = .perform(id: try need("id"), try action())
        case "draw": self = .draw(try action())
        case "clear": self = .clear(ids: json["ids"]?.array?.compactMap(\.string))
        case "release_all": self = .releaseAll
        case "approval_show":
            self = .approvalShow(
                Approval(
                    id: try need("approval"), digest: try need("digest"),
                    summary: try json["card"]?["sentence"]?.string ?? need("summary"), lines: Self.details(json["card"]?["lines"]),
                    about: json["card"]?["about"]?.string ?? "",
                    details: Self.details(json["details"]), notAsRequested: json["not_as_requested"]?.string,
                    isAboutMemory: json["kind"]?.string == "memory"))
        case "approval_hide": self = .approvalHide(id: try need("approval"))
        case "bar":
            guard let state = BarState(rawValue: try need("state")) else { throw ContractError.missing("state") }
            self = .bar(state, text: json["text"]?.string ?? "")
        case "say": self = .say(try need("text"))
        case "capture":
            guard let on = json["on"]?.bool else { throw ContractError.missing("on") }
            self = .capture(Sending(json, on: on))
        case "send": self = .send(track: try need("track"), payload: json["payload"] ?? .null)
        case "wake":
            guard let at = json["at_ms"]?.number, at >= 0 else { throw ContractError.missing("at_ms") }
            // The largest that a whole number in JSON surely keeps. It never comes.
            self = .wake(atMs: UInt64(min(at, 9_007_199_254_740_992)))
        case "epoch":
            guard let epoch = json["epoch"]?.int else { throw ContractError.missing("epoch") }
            self = .epoch(epoch)
        case "keep": self = .keep(id: try need("id"), text: try need("text"))
        case "keep_undo": self = .keepUndo(id: try need("id"))
        case let other: throw ContractError.unknownKind(other)
        }
    }

    public var name: String {
        switch self {
        case .checkTarget: "check_target"
        case .perform: "perform"
        case .draw: "draw"
        case .clear: "clear"
        case .releaseAll: "release_all"
        case .approvalShow: "approval_show"
        case .approvalHide: "approval_hide"
        case .bar: "bar"
        case .say: "say"
        case .capture: "capture"
        case .send: "send"
        case .wake: "wake"
        case .epoch: "epoch"
        case .keep: "keep"
        case .keepUndo: "keep_undo"
        }
    }

    /// About a step, whose control was looked at.
    var isQuestion: Bool { if case .approvalShow(let approval) = self { !approval.isAboutMemory } else { false } }

    /// Accepts a list of name and value pairs, or an object, whose names are then sorted.
    private static func details(_ json: JSONValue?) -> [Detail] {
        if let list = json?.array { return list.compactMap(Detail.init) }
        guard let fields = json?.object else { return [] }
        return fields.sorted { $0.key < $1.key }.compactMap { name, value in
            switch value {
            case .string(let text): Detail(name.capitalized, text)
            case .null: nil
            default: Detail(name.capitalized, value.text)
            }
        }
    }
}

extension Core {
    /// Fails if any effect cannot be read, because carrying out half of an answer is not safe.
    public func handle(_ event: CoreEvent, nowMs: UInt64) throws -> [CoreEffect] {
        guard let list = try? JSONValue(parsing: handle(event.json.text, nowMs: nowMs)).array else {
            throw ContractError.notJSON
        }
        return try list.map(CoreEffect.init)
    }
}
