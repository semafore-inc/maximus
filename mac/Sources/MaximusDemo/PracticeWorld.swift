import CoreGraphics
import Foundation
import MaximusKit
import Observation

/// One control in the practice window. Its place runs from 0 to 1000, like the points in the contract, so the window
/// and the hit test always agree.
public struct PracticeControl: Sendable, Equatable, Identifiable {
    public let id: String
    public let label: String
    public let role: String
    public let place: CGRect
    public var secure = false
    public var centre: ScreenPoint { ScreenPoint(x: place.midX, y: place.midY) }
}

public enum PracticeTab: String, Sendable, CaseIterable {
    case bookings = "Bookings"
    case draft = "Draft"
    case signIn = "Sign in"
}

/// Everything in the practice window: a small sheet with a chart, a message and a sign-in page. All of it is made up.
@MainActor @Observable public final class PracticeWorld {
    public enum Chart: String, Sendable { case line = "Line", bar = "Bar", pie = "Pie" }
    public enum Legend: String, Sendable { case top = "Legend top", bottom = "Legend bottom", right = "Legend right" }

    public static let months = ["March", "April", "May", "June"]
    public static let routes: [(name: String, values: [Int])] = [
        ("Harbour loop", [42, 58, 71, 96]), ("Seal island", [18, 27, 44, 63]), ("Night paddle", [9, 16, 31, 52]),
    ]

    public internal(set) var tab = PracticeTab.bookings
    public internal(set) var chart = Chart.line
    public internal(set) var legend = Legend.top
    public internal(set) var isBold = false
    /// Text by control id: the totals, the notes, the message.
    public internal(set) var text: [String: String] = [:]
    public internal(set) var isAttached = false
    public internal(set) var sentTo: [String] = []
    public internal(set) var focus: String?

    public init() {}

    public static func total(_ month: Int) -> String { String(routes.reduce(0) { $0 + $1.values[month] }) }

    public func reset(_ change: (PracticeWorld) -> Void = { _ in }) {
        tab = .bookings
        chart = .line
        legend = .top
        isBold = false
        text = [:]
        isAttached = false
        sentTo = []
        focus = nil
        change(self)
    }

    // MARK: Controls

    public var controls: [PracticeControl] { Self.tabs + Self.controls(in: tab) }

    public func control(_ id: String) -> PracticeControl? { controls.first { $0.id == id } }

    public func control(at point: ScreenPoint) -> PracticeControl? {
        controls.last { $0.place.contains(CGPoint(x: point.x, y: point.y)) }
    }

    /// Looks through every tab, for the script, which knows where things will be.
    public static func find(_ id: String) -> PracticeControl? {
        (tabs + PracticeTab.allCases.flatMap(controls(in:))).first { $0.id == id }
    }

    private static let tabs: [PracticeControl] = PracticeTab.allCases.enumerated().map { index, tab in
        PracticeControl(
            id: "tab-\(tab.rawValue)", label: tab.rawValue, role: "tab",
            place: CGRect(x: 30 + 130 * Double(index), y: 20, width: 120, height: 55))
    }

    private static func controls(in tab: PracticeTab) -> [PracticeControl] {
        func button(_ label: String, _ x: Double, _ y: Double, _ width: Double) -> PracticeControl {
            PracticeControl(id: label, label: label, role: "button", place: CGRect(x: x, y: y, width: width, height: 55))
        }
        switch tab {
        case .bookings:
            let totals = months.enumerated().map { index, month in
                PracticeControl(
                    id: "total-\(index)", label: "\(month) total", role: "text field",
                    place: CGRect(x: 230 + 110 * Double(index), y: 325, width: 110, height: 55))
            }
            return totals + [
                button("Bold", 700, 20, 80), button("Line", 720, 170, 80), button("Bar", 805, 170, 80),
                button("Pie", 890, 170, 80), button("Legend top", 720, 300, 250),
                button("Legend bottom", 720, 365, 250), button("Legend right", 720, 430, 250),
                PracticeControl(
                    id: "notes", label: "Notes", role: "text area", place: CGRect(x: 720, y: 560, width: 250, height: 380)),
            ]
        case .draft:
            func field(_ id: String, _ label: String, _ y: Double, _ height: Double, _ role: String = "text field") -> PracticeControl {
                PracticeControl(
                    id: id, label: label, role: role, place: CGRect(x: 160, y: y, width: 680, height: height))
            }
            return [
                field("to", "To", 130, 60), field("subject", "Subject", 205, 60), field("body", "Message", 280, 420, "text area"),
                button("Attach chart", 160, 730, 200), button("Send", 720, 860, 120),
            ]
        case .signIn:
            return [
                PracticeControl(
                    id: "password", label: "Password", role: "text field",
                    place: CGRect(x: 320, y: 420, width: 360, height: 60), secure: true)
            ]
        }
    }

    // MARK: What pressing does

    public func press(_ id: String) {
        guard let control = control(id) else { return }
        focus = control.role.hasPrefix("text") ? id : nil
        if let next = PracticeTab.allCases.first(where: { "tab-\($0.rawValue)" == id }) { tab = next }
        if let next = Chart(rawValue: id) { chart = next }
        if let next = Legend(rawValue: id) { legend = next }
        switch id {
        case "Bold": isBold.toggle()
        case "Attach chart": isAttached = true
        case "Send": send()
        default: break
        }
    }

    public func set(_ value: String, for id: String) { text[id] = value }

    private func send() {
        guard let to = text["to"], !to.isEmpty else { return }
        sentTo.append(to)
        text["to"] = nil
        text["subject"] = nil
        text["body"] = nil
        isAttached = false
    }

    /// What an approval should show for a press on this control.
    func context(for control: PracticeControl) -> [Detail] {
        guard control.id == "Send" else { return [] }
        return [
            Detail("To", text["to"] ?? ""), Detail("Subject", text["subject"] ?? ""),
            Detail("Attachment", isAttached ? "Spring bookings chart" : "None"), Detail("Message", text["body"] ?? ""),
        ]
    }
}
