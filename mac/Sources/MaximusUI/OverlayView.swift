import MaximusKit
import SwiftUI

/// Works out where a drawing goes. Points run from 0 to 1000 across the area.
struct DrawingShape {
    let path: Path
    /// The upper left corner, where the X sits.
    let corner: CGPoint
    let note: CGPoint
    let text: String

    init(_ drawing: Drawing, in area: CGSize, scale: CGFloat = 1) {
        let (action, words) = (drawing.action, drawing.words)
        func place(_ point: ScreenPoint) -> CGPoint {
            CGPoint(x: point.x / 1000 * area.width, y: point.y / 1000 * area.height)
        }
        let centre = action.point.map(place) ?? CGPoint(x: area.width / 2, y: area.height * 0.85)
        let size = action.size.map(place) ?? CGPoint(x: 44, y: 44)
        let box = CGRect(x: centre.x - size.x / 2, y: centre.y - size.y / 2, width: size.x, height: size.y)
        text = words
        var path = Path()
        var corner = box.origin
        var note = CGPoint(x: box.midX, y: box.maxY + 18 * scale)
        switch action.kind {
        case .circle: path.addEllipse(in: box)
        case .highlight: path.addRoundedRect(in: box, cornerSize: CGSize(width: 9, height: 9))
        case .point: path.addEllipse(in: box.insetBy(dx: box.width / 4, dy: box.height / 4))
        case .arrow:
            let end = action.end.map(place) ?? centre
            path = Self.arrow(from: centre, to: end)
            corner = CGPoint(x: min(centre.x, end.x), y: min(centre.y, end.y))
            note = CGPoint(x: centre.x, y: centre.y + 16 * scale)
        default:
            corner = CGPoint(x: centre.x, y: centre.y - 14 * scale)
            note = centre
        }
        self.path = path
        let half = CGFloat(text.count) * 3.7 * scale + 14
        // Words near an edge move in, so that they can always be read.
        self.note = CGPoint(
            x: min(max(note.x, half), max(area.width - half, half)), y: min(note.y, area.height - 14 * scale))
        let isNote = path.isEmpty
        let x = isNote ? CGPoint(x: self.note.x - half + 2, y: self.note.y - 13 * scale) : corner
        // The whole X stays inside, or it could not be pressed.
        self.corner = CGPoint(x: min(max(x.x, 10), max(area.width - 10, 10)), y: min(max(x.y, 10), max(area.height - 10, 10)))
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
    /// Only what belongs on this display is drawn. Without a number, everything.
    var display: Int?
    @Environment(\.accessibilityReduceMotion) private var calm
    @Environment(\.textScale) private var scale

    public init(session: Session, hasButtons: Bool = true, display: Int? = nil) {
        self.session = session
        self.hasButtons = hasButtons
        self.display = display
    }

    private func isHere(_ other: Int) -> Bool { display == nil || display == other }

    public var body: some View {
        GeometryReader { area in
            ZStack(alignment: .topLeading) {
                ForEach(session.drawings.filter { isHere($0.action.display) }) { drawing in
                    drawn(DrawingShape(drawing, in: area.size, scale: scale), drawing)
                }
                if let cursor = session.cursor, isHere(cursor.display) {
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
                // A light edge under the colour keeps the line visible on any background.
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
