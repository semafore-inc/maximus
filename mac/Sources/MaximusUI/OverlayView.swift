import MaximusKit
import SwiftUI

/// Works out where a drawing goes. Points run from 0 to 1000 across the area.
struct DrawingShape {
    let path: Path
    let note: CGPoint
    let text: String

    /// Between a control and the line around it.
    static let gap: CGFloat = 4
    /// So that the whole line shows, also around something at the edge of the screen, such as a menu.
    static let edge: CGFloat = 2
    /// The smallest ring that can be found at a glance.
    static let smallest: CGFloat = 26

    init(_ drawing: Drawing, in area: CGSize, scale: CGFloat = 1) {
        let action = drawing.action
        func place(_ point: ScreenPoint) -> CGPoint { CGPoint(x: point.x / 1000 * area.width, y: point.y / 1000 * area.height) }
        let moved = place(drawing.moved)
        func now(_ point: ScreenPoint) -> CGPoint { CGPoint(x: place(point).x + moved.x, y: place(point).y + moved.y) }
        let control = drawing.frame.map { frame in
            CGRect(origin: place(ScreenPoint(x: frame.x, y: frame.y)), size: CGSize(width: frame.width / 1000 * area.width, height: frame.height / 1000 * area.height))
        }
        let centre = action.point.map(now) ?? CGPoint(x: area.width / 2, y: area.height * 0.85)
        let away: (edge: CGPoint, side: MarkSide)? = if case .away(let edge, let side) = drawing.place { (place(edge), side) } else { nil }
        text = away == nil ? drawing.words : [drawing.words, drawing.way].filter { !$0.isEmpty }.joined(separator: ", ")
        var path = Path()
        /// What the words must leave free.
        var box = CGRect(origin: centre, size: .zero)
        switch action.kind {
        case _ where away != nil:
            guard let away else { break }
            let start = Self.start(of: away.edge, away.side)
            path = Self.arrow(from: start, to: away.edge)
            box = path.boundingRect
        case .circle, .highlight, .point:
            box = control.map(Self.around) ?? Self.estimate(action, at: centre, place)
            // An ellipse only holds a whole rectangle if it is larger by the square root of two.
            if action.kind == .circle, control != nil { box = box.insetBy(dx: -box.width * 0.207, dy: -box.height * 0.207) }
            let inside = box.intersection(CGRect(origin: .zero, size: area).insetBy(dx: Self.edge, dy: Self.edge))
            if !inside.isNull { box = inside }
            if action.kind == .circle {
                path.addEllipse(in: box)
            } else if action.kind == .point, control == nil {
                path.addEllipse(in: box)
            } else {
                path.addRoundedRect(in: box, cornerSize: CGSize(width: min(9, box.width / 2), height: min(9, box.height / 2)))
            }
        case .arrow:
            let start = action.point.map(now) ?? centre
            let aim = control.map { CGPoint(x: $0.midX, y: $0.midY) } ?? action.end.map(now) ?? centre
            let end = control.map { Self.edge(of: Self.around($0), from: start) } ?? aim
            path = Self.arrow(from: start, to: end)
            box = CGRect(origin: start, size: .zero)
        default: break
        }
        self.path = path
        let isNote = path.isEmpty
        let width = CGFloat(text.count) * 3.7 * scale + 14, height = 13 * scale
        // Below, and above where there is no room below. Words near an edge move in, so that they can always be read.
        let below = box.maxY + 5 + height, above = box.minY - 5 - height
        let y = isNote ? centre.y : below + height <= area.height || above < height ? below : above
        note = CGPoint(x: min(max(box.midX, width), max(area.width - width, width)), y: min(max(y, height), max(area.height - 14 * scale, height)))
    }

    static func around(_ control: CGRect) -> CGRect {
        let grown = control.insetBy(dx: -gap, dy: -gap)
        return grown.insetBy(dx: min(0, (grown.width - smallest) / 2), dy: min(0, (grown.height - smallest) / 2))
    }

    private static func estimate(_ action: Action, at centre: CGPoint, _ place: (ScreenPoint) -> CGPoint) -> CGRect {
        let size = action.size.map(place) ?? (action.kind == .point ? CGPoint(x: 30, y: 30) : CGPoint(x: 44, y: 44))
        return CGRect(x: centre.x - size.x / 2, y: centre.y - size.y / 2, width: size.x, height: size.y)
    }

    /// Where the line from a point to the middle of a box meets its edge. From inside, the middle itself.
    private static func edge(of box: CGRect, from start: CGPoint) -> CGPoint {
        let middle = CGPoint(x: box.midX, y: box.midY)
        let (dx, dy) = (start.x - middle.x, start.y - middle.y)
        guard !box.contains(start) else { return middle }
        let part = min(dx == 0 ? .infinity : box.width / 2 / abs(dx), dy == 0 ? .infinity : box.height / 2 / abs(dy))
        return CGPoint(x: middle.x + dx * part, y: middle.y + dy * part)
    }

    /// An arrow to something out of sight lies inside of the list, and its end at the edge.
    private static func start(of edge: CGPoint, _ side: MarkSide) -> CGPoint {
        let length: CGFloat = 40
        return switch side {
        case .up: CGPoint(x: edge.x, y: edge.y + length)
        case .down: CGPoint(x: edge.x, y: edge.y - length)
        case .left: CGPoint(x: edge.x + length, y: edge.y)
        case .right: CGPoint(x: edge.x - length, y: edge.y)
        }
    }

    private static func arrow(from start: CGPoint, to end: CGPoint) -> Path {
        let angle = atan2(end.y - start.y, end.x - start.x)
        var path = Path()
        path.move(to: start)
        path.addLine(to: end)
        for side in [-0.45, 0.45] {
            path.move(to: end)
            path.addLine(to: CGPoint(x: end.x - 17 * cos(angle + side), y: end.y - 17 * sin(angle + side)))
        }
        return path
    }
}

/// Maximus's cursor and drawings, on top of the whole screen.
public struct OverlayView: View {
    let session: Session
    @Environment(\.accessibilityReduceMotion) private var calm
    @Environment(\.textScale) private var scale

    public init(session: Session) { self.session = session }

    public var body: some View {
        GeometryReader { area in
            ZStack(alignment: .topLeading) {
                ForEach(session.drawings.filter(\.isVisible)) { drawing in
                    drawn(DrawingShape(drawing, in: area.size, scale: scale))
                }
                if let cursor = session.cursor {
                    own(cursor).offset(place(cursor.point, area.size))
                        .animation(calm ? nil : .easeOut(duration: Self.travel(cursor)), value: cursor.point)
                }
            }
        }
        .allowsHitTesting(false)
    }

    /// Without any wait before the click the way is still drawn, so that the eye can follow. Nothing waits for that.
    private static func travel(_ cursor: OwnCursor) -> Double { Double(max(cursor.travelMs, 90)) / 1000 }

    private func place(_ point: ScreenPoint, _ area: CGSize) -> CGSize {
        CGSize(width: point.x / 1000 * area.width, height: point.y / 1000 * area.height)
    }

    private func drawn(_ shape: DrawingShape) -> some View {
        ZStack(alignment: .topLeading) {
            // A light edge under the colour, and a dark one under that, keep the line visible on any background.
            shape.path.stroke(Look.ink.opacity(0.55), style: StrokeStyle(lineWidth: 9, lineCap: .round, lineJoin: .round))
            shape.path.stroke(.white, style: StrokeStyle(lineWidth: 7, lineCap: .round, lineJoin: .round))
            shape.path.stroke(Look.hot, style: StrokeStyle(lineWidth: 3.5, lineCap: .round, lineJoin: .round))
            if !shape.text.isEmpty {
                Text(shape.text).sized(13, .semibold).foregroundStyle(.white).fixedSize()
                    .padding(.horizontal, 10).padding(.vertical, 4)
                    .background(Look.hot, in: .rect(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(.white, lineWidth: 1.5))
                    .position(shape.note)
            }
        }
    }

    private func own(_ cursor: OwnCursor) -> some View {
        let resting = session.bar == .paused || session.bar == .review
        return pointer(Look.hot, session.bar == .paused ? "Paused" : session.bar == .review ? "Waiting" : "Maximus", hollow: resting)
            .background(alignment: .topLeading) { if !calm { Ripple(count: cursor.clicks) } }
    }

    private func pointer(_ colour: Color, _ name: String, hollow: Bool = false) -> some View {
        HStack(alignment: .bottom, spacing: 0) {
            CursorShape().fill(hollow ? .white : colour)
                .overlay(CursorShape().stroke(hollow ? colour : .white, style: StrokeStyle(lineWidth: 1.6, lineJoin: .round)))
                .frame(width: 20, height: 21)
            Text(name).sized(11, .semibold).foregroundStyle(hollow ? colour : .white).fixedSize()
                .padding(.horizontal, 7).padding(.vertical, 1.5)
                .background(hollow ? .white : colour, in: .rect(cornerRadius: 7))
                .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(hollow ? colour : .white, lineWidth: 1.2))
                .offset(x: -3, y: 13)
        }
        .shadow(color: .black.opacity(0.35), radius: 2, y: 1)
        .accessibilityHidden(true)
    }
}

private struct CursorShape: Shape {
    func path(in area: CGRect) -> Path {
        Path { path in
            path.move(to: .zero)
            path.addLine(to: CGPoint(x: area.width, y: area.height * 0.4))
            path.addLine(to: CGPoint(x: area.width * 0.52, y: area.height * 0.54))
            path.addLine(to: CGPoint(x: area.width * 0.34, y: area.height))
            path.closeSubpath()
        }
    }
}

private struct Ripple: View {
    let count: Int
    @State private var isOut = false
    var body: some View {
        Circle().stroke(Look.hot, lineWidth: 3).frame(width: 36, height: 36)
            .scaleEffect(isOut ? 1.2 : 0.2).opacity(isOut || count == 0 ? 0 : 1)
            .offset(x: -18, y: -18)
            .onChange(of: count) {
                isOut = false
                withAnimation(.easeOut(duration: 0.45)) { isOut = true }
            }
    }
}
