import CoreGraphics
import MaximusKit

/// A place for the bar: one of the three that the person can choose, or below it at the bottom of the screen.
struct BarSpot: Equatable {
    var corner: BarCorner
    var isAtBottom = false

    /// How far the bar stays from a control. What opens below a field should show, too.
    static let margin: CGFloat = 24

    func frame(of size: CGSize, in area: CGRect) -> CGRect {
        let x =
            switch corner {
            case .left: area.minX + 4
            case .centre: area.midX - size.width / 2
            case .right: area.maxX - size.width - 4
            }
        return CGRect(origin: CGPoint(x: x, y: isAtBottom ? area.minY : area.maxY - size.height), size: size)
    }

    /// Where the person wants the bar, unless it would lie over a point that has to be free.
    /// - Parameters:
    ///   - points: the most important first, which are those of the next step.
    ///   - now: where it went to make way. It stays there while it can, so that it does not hop with every step.
    ///   - field: what Maximus types into. A large one is always covered a little, so the place that covers least is taken.
    static func choose(home: BarCorner, now: BarSpot?, size: CGSize, in area: CGRect, clearOf points: [CGPoint], field: CGRect? = nil) -> BarSpot {
        let home = BarSpot(corner: home)
        guard let first = field.map({ CGPoint(x: $0.midX, y: $0.midY) }) ?? points.first else { return home }
        func distance(_ spot: BarSpot) -> CGFloat { abs(spot.frame(of: size, in: area).midX - first.x) }
        let others = BarCorner.allCases.map { BarSpot(corner: $0) }.sorted { distance($0) > distance($1) }
        let below = others.map { BarSpot(corner: $0.corner, isAtBottom: true) }
        let all = [now, home].compactMap { $0 } + others + below
        func covers(_ spot: BarSpot, _ point: CGPoint) -> Bool { spot.frame(of: size, in: area).insetBy(dx: -margin, dy: -margin).contains(point) }
        guard let field else {
            // The last ones are given up first: a covered mark is a pity, and a covered control stops the step.
            for count in stride(from: points.count, to: 0, by: -1) {
                if let spot = all.first(where: { spot in !points.prefix(count).contains { covers(spot, $0) } }) { return spot }
            }
            return home
        }
        func covered(_ spot: BarSpot, _ margin: CGFloat) -> CGFloat {
            let part = spot.frame(of: size, in: area).insetBy(dx: -margin, dy: -margin).intersection(field)
            return part.isNull ? 0 : part.width * part.height
        }
        // The points are only those of marks then. They decide between places that leave the field equally free.
        func cost(_ spot: BarSpot) -> (CGFloat, CGFloat, Int) { (covered(spot, 0), covered(spot, margin), points.count { covers(spot, $0) }) }
        return all.min { cost($0) < cost($1) } ?? home
    }

    /// Accessibility counts from the top left of the main display, and windows from its bottom left.
    static func turned(_ frame: CGRect, under main: CGRect) -> CGRect {
        CGRect(x: frame.minX, y: main.maxY - frame.maxY, width: frame.width, height: frame.height)
    }
}
