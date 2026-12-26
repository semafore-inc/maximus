import Foundation

/// A frame from 0 to 1000 across the display that a picture shows, from the upper left.
public struct ScreenFrame: Sendable, Hashable {
    public var x: Double, y: Double, width: Double, height: Double
    public init(x: Double, y: Double, width: Double, height: Double) {
        (self.x, self.y, self.width, self.height) = (x, y, width, height)
    }
    public var middle: ScreenPoint { ScreenPoint(x: x + width / 2, y: y + height / 2) }
}

/// What a mark is meant for, as the server wrote it. The place is the model's estimate.
public struct MarkWish: Sendable, Equatable {
    public let id: String
    public let display: Int
    public let point: ScreenPoint
    public let size: ScreenPoint?
    /// The words beside the mark. Most often the name of the control.
    public let name: String
    public init(id: String, display: Int = 1, point: ScreenPoint, size: ScreenPoint? = nil, name: String) {
        (self.id, self.display, self.point, self.size, self.name) = (id, display, point, size, name)
    }
}

/// Where a mark belongs right now.
public enum MarkPlace: Sendable, Equatable {
    /// A control with a fitting name, and what shows of it.
    case control(ScreenFrame, label: String)
    /// No control fits, so the estimate holds. What lies there has moved by this much since.
    case spot(moved: ScreenPoint)
    /// It is there, but has to be scrolled to first. The point is at the edge that it is behind.
    case away(ScreenPoint, MarkSide)
    /// It is still there, but nobody can see it: scrolled away, covered or minimised.
    case covered
    case gone
}

public enum MarkSide: String, Sendable { case up, down, left, right }

/// Finds the real control for a mark, and looks where it is later. The real one asks Accessibility; tests answer themselves.
@MainActor public protocol MarkPlacing: AnyObject {
    /// Answers later, and never keeps the main thread waiting.
    func find(_ wish: MarkWish, reply: @escaping @MainActor (MarkPlace) -> Void)
    /// Where the marks are that were found before. One that is missing in the answer could not be asked, and stays as it is.
    func follow(_ ids: [String], reply: @escaping @MainActor ([String: MarkPlace]) -> Void)
    func forget(_ ids: [String])
    /// A step reads its control or happens now, and the other apps should answer nothing else. A look waits until that is over.
    func hold(_ on: Bool)
}

/// Keeps what is drawn on the screen: puts marks on the real control, moves them along with it, and takes them away.
@MainActor final class MarkKeeper {
    /// The estimate shows after this time if the control was not found yet. A mark that jumps is worse than one that comes
    /// a moment later.
    static let patienceMs: UInt64 = 150
    /// While something moves, and otherwise.
    static let quickMs: UInt64 = 60
    static let calmMs: UInt64 = 250
    /// Pictures show only this one, and so do the drawings.
    static let display = 1
    private static let widest = 400.0

    private let finder: (any MarkPlacing)?
    private let clock: any SessionClock
    private let onChange: @MainActor () -> Void
    private var all: [Drawing] = [] { didSet { if all != oldValue { onChange() } } }
    /// Not shown yet, because the control is still being looked for.
    private var waiting: Set<String> = []
    /// The turn of each drawing, so that an answer for an older one with the same name counts nothing.
    private var turns: [String: Int] = [:]
    private var turn = 0
    private var isFollowing = false
    /// The request that the next drawing belongs to.
    var ask: Int?

    init(_ finder: (any MarkPlacing)?, clock: any SessionClock, onChange: @escaping @MainActor () -> Void) {
        (self.finder, self.clock, self.onChange) = (finder, clock, onChange)
    }

    var drawings: [Drawing] { waiting.isEmpty ? all : all.filter { !waiting.contains($0.id) } }

    func hold(_ on: Bool) { finder?.hold(on) }

    // MARK: Coming and going

    func draw(_ action: Action) {
        remove { $0.id == action.id }
        guard action.display == Self.display else { return }
        var drawing = Drawing(action: action)
        drawing.ask = ask
        // What belongs to an earlier request is over once a newer one shows something.
        if let ask { nextRequest(ask) }
        turn += 1
        let mine = turn
        turns[drawing.id] = mine
        let wish = finder == nil ? nil : drawing.wish
        if wish != nil { waiting.insert(drawing.id) }
        all.append(drawing)
        let tooMany = Set(all.dropLast(Session.mostDrawings).map(\.id))
        if !tooMany.isEmpty { remove { tooMany.contains($0.id) } }
        guard let finder, let wish else { return }
        finder.find(wish) { [weak self] place in
            guard let self, turns[wish.id] == mine else { return }
            put(wish.id, place == .gone ? .spot(moved: ScreenPoint(x: 0, y: 0)) : place)
            show(wish.id)
            follow()
        }
        clock.at(clock.nowMs + Self.patienceMs) { [weak self] in
            if let self, turns[wish.id] == mine { show(wish.id) }
        }
    }

    func remove(where isOver: (Drawing) -> Bool) {
        let ids = all.filter(isOver).map(\.id)
        guard !ids.isEmpty else { return }
        waiting.subtract(ids)
        ids.forEach { turns[$0] = nil }
        finder?.forget(ids)
        all.removeAll { ids.contains($0.id) }
    }

    /// The person asked for something else, so marks for what they asked before only stand in the way.
    func nextRequest(_ ask: Int) { remove { $0.ask.map { $0 < ask } ?? false } }

    private func show(_ id: String) {
        guard waiting.remove(id) != nil else { return }
        onChange()
    }

    private func put(_ id: String, _ place: MarkPlace) {
        guard let index = all.firstIndex(where: { $0.id == id }), all[index].place != place else { return }
        all[index].place = place
    }

    // MARK: Following

    private func follow() {
        guard !isFollowing, let finder else { return }
        let ids = all.filter { $0.place != nil }.map(\.id)
        guard !ids.isEmpty else { return }
        isFollowing = true
        let asked = turns
        finder.follow(ids) { [weak self] places in
            guard let self else { return }
            let before = all
            for (id, place) in places where turns[id] == asked[id] {
                if place == .gone { remove { $0.id == id } } else { put(id, place) }
            }
            clock.at(clock.nowMs + (all == before ? Self.calmMs : Self.quickMs)) { [weak self] in
                self?.isFollowing = false
                self?.follow()
            }
        }
    }

    // MARK: What the bar needs

    /// What Maximus's own bar must not cover, and nothing for a mark that nobody can see.
    var points: [ScreenPoint] {
        drawings.flatMap { drawing -> [ScreenPoint] in
            guard drawing.isVisible else { return [] }
            guard let frame = drawing.frame else {
                if case .away(let edge, _) = drawing.place { return [edge] }
                return drawing.target.map { [ScreenPoint(x: $0.x + drawing.moved.x, y: $0.y + drawing.moved.y)] } ?? []
            }
            let middle = frame.middle
            // The bar cannot leave the whole of something wide.
            guard frame.width < Self.widest else { return [middle] }
            return [middle, ScreenPoint(x: frame.x, y: middle.y), ScreenPoint(x: frame.x + frame.width, y: middle.y)]
        }
    }

    /// The answer in words, for a server that only drew: "Here: View, then Appearance."
    var answer: String {
        let newest = all.compactMap(\.ask).max()
        var names: [String] = []
        for drawing in drawings where drawing.ask == newest {
            guard let name = drawing.shortName else { continue }
            let words = drawing.way.isEmpty ? name : "\(name) (\(drawing.way))"
            if names.last != words { names.append(words) }
        }
        return names.isEmpty ? "" : "Here: \(names.prefix(4).joined(separator: ", then "))."
    }
}

extension Drawing {
    /// What it points at. For an arrow, that is where it ends.
    var target: ScreenPoint? { action.kind == .arrow ? action.end : action.point }

    /// A note says something of its own and marks no control. It is still followed, because it lies beside something.
    var wish: MarkWish? {
        guard let point = target, action.kind.isDrawing, action.kind != .clear else { return nil }
        let isNote = action.kind == .note
        return MarkWish(id: id, display: action.display, point: point, size: action.kind == .arrow ? nil : action.size, name: isNote ? MarkWish.nothing : words)
    }

    /// The frame of the control that it marks.
    public var frame: ScreenFrame? { if case .control(let frame, _) = place { frame } else { nil } }
    public var moved: ScreenPoint { if case .spot(let moved) = place { moved } else { ScreenPoint(x: 0, y: 0) } }
    public var isVisible: Bool { place != .covered }

    /// Where to scroll, for something that is out of sight. Otherwise empty.
    public var way: String {
        guard case .away(_, let side) = place else { return "" }
        return switch side {
        case .up: "further up"
        case .down: "further down"
        case .left: "further left"
        case .right: "further right"
        }
    }

    private static let longestName = 40

    /// A name to say. Whole sentences are for the screen, so then the control's own name counts.
    var shortName: String? {
        guard ![.note, .clear].contains(action.kind) else { return nil }
        var name = words.trimmingCharacters(in: .whitespacesAndNewlines)
        if name.isEmpty || name.count > Self.longestName, case .control(_, let label) = place { name = label }
        name = name.trimmingCharacters(in: CharacterSet(charactersIn: ".,:;!").union(.whitespacesAndNewlines))
        return name.isEmpty || name.count > Self.longestName ? nil : name
    }
}

extension MarkWish {
    /// Marks no control, however close one is.
    public static let nothing = "\u{0}"
    public var isForControl: Bool { name != Self.nothing }
}

/// Whether the words beside a mark mean a control with this name.
public enum NameFit: Int, Sendable, Comparable {
    case no, partly, whole
    public static func < (one: NameFit, other: NameFit) -> Bool { one.rawValue < other.rawValue }

    /// Said about a control, and no part of its name.
    private static let about: Set<String> = [
        "the", "a", "here", "this", "click", "press", "choose", "open", "button", "menu", "tab", "field", "icon", "link", "checkbox", "row", "box",
        "cell", "picture", "image", "photo", "word", "zeile", "zelle", "bild", "wort",
        "der", "die", "das", "hier", "klicken", "knopf", "taste", "feld", "symbol", "menü",
    ]
    /// Shorter words are in everything.
    private static let fewestLetters = 3

    public static func of(_ label: String, in words: String) -> NameFit {
        let (one, other) = (split(label), split(words))
        guard !one.isEmpty, !other.isEmpty else {
            // Only signs, such as "+".
            let (a, b) = (label.trimmingCharacters(in: .whitespacesAndNewlines), words.trimmingCharacters(in: .whitespacesAndNewlines))
            return !a.isEmpty && a == b ? .whole : .no
        }
        if one == other { return .whole }
        let (bareOne, bareOther) = (one.filter { !about.contains($0) }, other.filter { !about.contains($0) })
        if !bareOne.isEmpty, bareOne == bareOther { return .whole }
        let (short, long) = one.count < other.count ? (one, other) : (other, one)
        guard short.contains(where: { !about.contains($0) }), short.reduce(0, { $0 + $1.count }) >= fewestLetters else { return .no }
        return long.indices.dropLast(short.count - 1).contains { long[$0...].starts(with: short) } ? .partly : .no
    }

    /// Whether the words are about a whole row.
    public static func saysRow(_ words: String) -> Bool { split(words).contains { ["row", "zeile"].contains($0) } }

    private static func split(_ text: String) -> [String] {
        text.folding(options: [.caseInsensitive, .widthInsensitive], locale: nil).split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }
}
