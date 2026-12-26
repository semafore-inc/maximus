import AppKit
@testable import MaximusKit
import SwiftUI
import Testing

@testable import MaximusUI

/// Where the line, the words and the X of a drawing go.
@MainActor struct MarkShapeTests {
    private let area = CGSize(width: 1000, height: 1000)

    private func drawing(_ kind: String, text: String = "Save", on frame: ScreenFrame?, end: ScreenPoint? = nil) throws -> Drawing {
        var fields: [String: JSONValue] = [
            "epoch": 1, "task": "t", "rev": 1, "id": "d", "frame": 1, "kind": .string(kind), "x": 500, "y": 500, "text": .string(text),
        ]
        if let end { (fields["x2"], fields["y2"]) = (.number(end.x), .number(end.y)) }
        var drawing = Drawing(action: try Action(.object(fields)))
        drawing.place = frame.map { .control($0, label: "Save") }
        return drawing
    }

    nonisolated private static let controls = [
        ScreenFrame(x: 300, y: 300, width: 80, height: 24), ScreenFrame(x: 0, y: 0, width: 60, height: 20), ScreenFrame(x: 940, y: 980, width: 60, height: 20),
        ScreenFrame(x: 0, y: 500, width: 1000, height: 40), ScreenFrame(x: 600, y: 2, width: 12, height: 12),
    ]

    @Test(arguments: ["point", "highlight", "circle"], controls) func theLineGoesAroundTheControl(_ kind: String, _ frame: ScreenFrame) throws {
        let shape = DrawingShape(try drawing(kind, on: frame), in: area)
        let control = CGRect(x: frame.x, y: frame.y, width: frame.width, height: frame.height)
        let screen = CGRect(origin: .zero, size: area).insetBy(dx: 2, dy: 2)
        #expect(shape.path.boundingRect.insetBy(dx: -0.01, dy: -0.01).contains(control.intersection(screen)))
        #expect(screen.insetBy(dx: -0.01, dy: -0.01).contains(shape.path.boundingRect), "the whole line shows")
        if kind != "circle" { #expect(shape.path.boundingRect.width <= max(control.width + 8, 26) + 0.01) }
        // Inside of the line, the control can be read and pressed.
        #expect(shape.path.contains(CGPoint(x: control.midX, y: control.midY)))
        #expect(!control.insetBy(dx: 1, dy: 1).contains(shape.note), "the words hide nothing")
    }

    /// The X takes clicks. On the control, it would catch the click that the mark asks for.
    @Test(arguments: controls) func theXIsNeverOnTheControl(_ frame: ScreenFrame) throws {
        for kind in ["point", "highlight", "circle"] {
            let shape = DrawingShape(try drawing(kind, on: frame), in: area)
            let button = CGRect(x: shape.corner.x - 9.5, y: shape.corner.y - 9.5, width: 19, height: 19)
            #expect(!button.intersects(CGRect(x: frame.x, y: frame.y, width: frame.width, height: frame.height)), "\(kind) \(frame)")
            #expect(CGRect(origin: .zero, size: area).insetBy(dx: -0.6, dy: -0.6).contains(button))
        }
    }

    @Test func anArrowEndsAtTheEdgeOfTheControl() throws {
        let shape = DrawingShape(try drawing("arrow", on: Self.controls[0], end: ScreenPoint(x: 330, y: 330)), in: area)
        let bounds = shape.path.boundingRect
        // From the lower right, it stops 4 points below the control and not on it.
        #expect(bounds.minY >= 324 && bounds.minY <= 330 && bounds.maxY >= 499)
        #expect(!CGRect(x: 300, y: 300, width: 80, height: 24).contains(shape.corner))
    }

    @Test(arguments: [MarkSide.up, .down, .left, .right]) func anArrowPointsToWhatIsOutOfSight(_ side: MarkSide) throws {
        var drawing = try drawing("highlight", text: "Lisbon", on: nil)
        let edge = ScreenPoint(x: 400, y: 600)
        drawing.place = .away(edge, side)
        let shape = DrawingShape(drawing, in: area)
        #expect(shape.text == "Lisbon, \(drawing.way)")
        let bounds = shape.path.boundingRect.insetBy(dx: -0.01, dy: -0.01)
        #expect(bounds.contains(CGPoint(x: edge.x, y: edge.y)) && max(bounds.width, bounds.height) < 41)
        let middle = CGPoint(x: bounds.midX, y: bounds.midY)
        switch side {
        case .up: #expect(middle.y > edge.y)
        case .down: #expect(middle.y < edge.y)
        case .left: #expect(middle.x > edge.x)
        case .right: #expect(middle.x < edge.x)
        }
    }

    @Test func anEstimateMovesAlong() throws {
        var drawing = try drawing("point", on: nil)
        let before = DrawingShape(drawing, in: area)
        drawing.place = .spot(moved: ScreenPoint(x: 20, y: -30))
        let after = DrawingShape(drawing, in: area)
        #expect(after.path.boundingRect == before.path.boundingRect.offsetBy(dx: 20, dy: -30))
        #expect(after.corner == CGPoint(x: before.corner.x + 20, y: before.corner.y - 30))
    }

    /// In a full-screen app on a Mac with a camera in its display, macOS keeps a strip free at the top. The drawings count from
    /// the edge of the display all the same.
    @Test func theStripAroundTheCameraMovesNothing() throws {
        let (model, _, _) = Snapshots.pretendServer()
        func top(ignoring: Bool, strip: CGFloat) -> CGFloat {
            final class Seen { var top = CGFloat.nan }
            let seen = Seen()
            let probe = GeometryReader { place in
                Color.clear.onAppear { seen.top = place.frame(in: .global).minY }.onChange(of: place.size, initial: true) { seen.top = place.frame(in: .global).minY }
            }.overlay { OverlayRoot(model: model) }
            let host = NSHostingView(rootView: ignoring ? AnyView(probe.ignoresSafeArea()) : AnyView(probe))
            host.sizingOptions = []
            host.additionalSafeAreaInsets = NSEdgeInsets(top: strip, left: 0, bottom: 0, right: 0)
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 800, height: 600), styleMask: .borderless, backing: .buffered, defer: true)
            window.contentView = host
            host.layoutSubtreeIfNeeded()
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
            return seen.top
        }
        #expect(top(ignoring: false, strip: 38) == 38, "or this proves nothing")
        #expect(top(ignoring: true, strip: 38) == 0)
    }
}
