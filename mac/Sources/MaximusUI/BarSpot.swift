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
    /// - Parameter now: where it went to make way. It stays there while it can, so that it does not hop with every step.
    static func choose(home: BarCorner, now: BarSpot?, size: CGSize, in area: CGRect, clearOf points: [CGPoint]) -> BarSpot {
        let home = BarSpot(corner: home)
        guard let first = points.first else { return home }
        func distance(_ spot: BarSpot) -> CGFloat { abs(spot.frame(of: size, in: area).midX - first.x) }
        let others = BarCorner.allCases.map { BarSpot(corner: $0) }.sorted { distance($0) > distance($1) }
        let below = others.map { BarSpot(corner: $0.corner, isAtBottom: true) }
        let isFree = { (spot: BarSpot) in
            let near = spot.frame(of: size, in: area).insetBy(dx: -margin, dy: -margin)
            return !points.contains(where: near.contains)
        }
        return ([now, home].compactMap { $0 } + others + below).first(where: isFree) ?? home
    }
}
