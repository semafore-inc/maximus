import CoreGraphics
import Foundation
import MaximusKit

/// Something on the screen that a mark could be for.
struct MarkCandidate {
    let element: Element
    let namer: Element
    let label: String
    let fit: NameFit
    let frame: CGRect
    var shown: CGRect
    let pane: Pane
    let clips: [Element]
    /// What stands against it besides the distance: words in a text count less than a control, and other signs less than the same.
    let cost: Double
    /// The role of words or a picture on their own. An icon and the text below it are no two of a kind.
    var text: String?
    /// How far the estimate is from its edge, in thousandths of the display. Nothing if the estimate lies on it.
    var miss = 0.0
    var distance = 0.0
    var words: MarkWords?
    var typed: (field: Element, words: MarkWords)?

    var total: Double { cost + distance }

    /// What is left if a thing and its parts count as one. A box with two of them inside does not make one of them.
    static func distinct(_ all: [MarkCandidate]) -> [MarkCandidate] {
        let single = all.reduce(into: [MarkCandidate]()) { kept, one in if !kept.contains(where: one.isSame) { kept.append(one) } }
        let inner = all.filter { one in !all.contains { $0.frame.area < one.frame.area && $0.isSame(as: one) } }
        let apart = inner.reduce(into: [MarkCandidate]()) { kept, one in if !kept.contains(where: one.isSame) { kept.append(one) } }
        return apart.count > single.count ? apart : single
    }

    /// A heading and the words in it have the same name and are one thing.
    func isSame(as other: MarkCandidate) -> Bool {
        element.node.id == other.element.node.id && words == other.words || frame.insetBy(dx: -2, dy: -2).contains(other.frame)
            || other.frame.insetBy(dx: -2, dy: -2).contains(frame)
    }
}

/// Which of all candidates around the estimate is meant.
enum MarkChoice {
    case none
    case found(MarkCandidate)
    /// This one is the nearest, and another fits as well and is about as near. Nobody knows which one is meant.
    case unclear(MarkCandidate)

    /// A name that fits as well has to be at least so many times as far away, and so much farther. In thousandths of the display.
    /// If the estimate lies on one of them only, that one is meant: on recorded answers of models it did for 244 of 260.
    /// Most of the others were 11 to 36 off, so twice as far would decide nothing.
    static let timesAsFar = 3.0
    static let farther = 20.0

    var nearest: MarkCandidate? {
        switch self {
        case .none: nil
        case .found(let one), .unclear(let one): one
        }
    }

    /// - Parameter isInFront: whether somebody can see it there. This asks another app, so only those are asked about that count.
    static func among(_ all: [MarkCandidate], isInFront: (MarkCandidate) -> Bool) -> MarkChoice {
        // The full name of a control counts more than any distance. Words in a text are only weighed against the best control.
        let controls = all.filter { $0.words == nil }.sorted { (min($1.fit, .whole), $0.total) < (min($0.fit, .whole), $1.total) }
        let words = all.filter { $0.words != nil }.sorted { $0.total < $1.total }
        let firsts = [controls, words].compactMap { $0.first(where: isInFront) }
        guard let best = firsts.min(by: { $0.total < $1.total }) else { return .none }
        let isUnclear = all.contains { isRival($0, of: best) && isInFront($0) }
        return isUnclear ? .unclear(best) : .found(best)
    }

    private static func isRival(_ one: MarkCandidate, of best: MarkCandidate) -> Bool {
        guard one.fit == best.fit, one.text == best.text, (one.words == nil) == (best.words == nil), !one.isSame(as: best) else { return false }
        if best.miss <= 0 { return one.miss <= 0 }
        return one.miss < best.miss * timesAsFar || one.miss < best.miss + farther
    }
}
