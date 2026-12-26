import MaximusKit
import SwiftUI

/// Works out where a drawing goes. Points run from 0 to 1000 across the area.
struct DrawingShape {
    let path: Path
    /// The middle of the X.
    let corner: CGPoint
    let note: CGPoint
    let text: String

    /// Between a control and the line around it.
    static let gap: CGFloat = 4
    /// The X is 19 points wide.
    static let half: CGFloat = 10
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
        /// What the words and the X must leave free.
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
        let words = CGRect(x: note.x - width, y: note.y - height, width: width * 2, height: height * 2)
        corner = Self.corner(of: isNote ? words : box, clearOf: isNote || text.isEmpty ? nil : words, in: area)
    }

    static func around(_ control: CGRect) -> CGRect {
        let grown = control.insetBy(dx: -gap, dy: -gap)
        return grown.insetBy(dx: min(0, (grown.width - smallest) / 2), dy: min(0, (grown.height - smallest) / 2))
    }

    private static func estimate(_ action: Action, at centre: CGPoint, _ place: (ScreenPoint) -> CGPoint) -> CGRect {
        let size = action.size.map(place) ?? (action.kind == .point ? CGPoint(x: 30, y: 30) : CGPoint(x: 44, y: 44))
        return CGRect(x: centre.x - size.x / 2, y: centre.y - size.y / 2, width: size.x, height: size.y)
    }

    /// The X takes clicks, so it lies beside what is marked and not on it. The whole X stays inside, or it could not be pressed.
    private static func corner(of box: CGRect, clearOf words: CGRect?, in area: CGSize) -> CGPoint {
        let out = half + 1
        let places = [
            CGPoint(x: box.minX - out, y: box.minY - out), CGPoint(x: box.maxX + out, y: box.minY - out),
            CGPoint(x: box.minX - out, y: box.maxY + out), CGPoint(x: box.maxX + out, y: box.maxY + out),
            CGPoint(x: box.minX - out, y: box.midY), CGPoint(x: box.maxX + out, y: box.midY),
            CGPoint(x: box.midX, y: box.maxY + out), CGPoint(x: box.midX, y: box.minY - out),
        ]
        let inside = CGRect(origin: .zero, size: area).insetBy(dx: half, dy: half)
        func isFree(_ point: CGPoint) -> Bool {
            let button = CGRect(x: point.x - half, y: point.y - half, width: half * 2, height: half * 2)
            return inside.insetBy(dx: -0.1, dy: -0.1).contains(point) && !(words?.intersects(button) ?? false)
        }
        if let free = places.first(where: isFree) { return free }
        return CGPoint(x: min(max(places[0].x, half), max(area.width - half, half)), y: min(max(places[0].y, half), max(area.height - half, half)))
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
    /// False when this covers the screen: clicks must pass through, so each X is a small window of its own.
    var hasButtons = true
    @Environment(\.accessibilityReduceMotion) private var calm
    @Environment(\.textScale) private var scale

    public init(session: Session, hasButtons: Bool = true) {
        self.session = session
        self.hasButtons = hasButtons
    }

    public var body: some View {
        GeometryReader { area in
            ZStack(alignment: .topLeading) {
                ForEach(session.drawings.filter(\.isVisible)) { drawing in
                    drawn(DrawingShape(drawing, in: area.size, scale: scale), drawing)
                }
                if let cursor = session.cursor {
                    own(cursor).offset(place(cursor.point, area.size))
                        .animation(calm ? nil : .easeOut(duration: Self.travel(cursor)), value: cursor.point)
                        .allowsHitTesting(false)
                }
            }
        }
    }

    /// Without any wait before the click the way is still drawn, so that the eye can follow. Nothing waits for that.
    private static func travel(_ cursor: OwnCursor) -> Double { Double(max(cursor.travelMs, 90)) / 1000 }

    private func place(_ point: ScreenPoint, _ area: CGSize) -> CGSize {
        CGSize(width: point.x / 1000 * area.width, height: point.y / 1000 * area.height)
    }

    private func drawn(_ shape: DrawingShape, _ drawing: Drawing) -> some View {
        ZStack(alignment: .topLeading) {
            Group {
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
            .allowsHitTesting(false)
            if hasButtons {
                RemoveButton(text: shape.text) { session.remove(drawing: drawing.id) }
                    .position(shape.corner)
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

struct RemoveButton: View {
    let text: String
    let remove: () -> Void
    var body: some View {
        Button(action: remove) {
            Image(systemName: "xmark").font(.system(size: 9, weight: .bold)).foregroundStyle(.white)
                .frame(width: 19, height: 19)
                .background(Look.ink, in: .circle).overlay(Circle().strokeBorder(.white, lineWidth: 1.5))
                .contentShape(.circle)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(text.isEmpty ? "Remove drawing" : "Remove drawing: \(text)")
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
