import CoreGraphics
import Foundation

public enum TryOutStep: String, CaseIterable, Sendable, Identifiable {
    case look, listen, read, window, controls, circle, press, type
    public var id: String { rawValue }
    public var words: String {
        switch self {
        case .look: "Take pictures for 3 seconds"
        case .listen: "Listen for 5 seconds"
        case .read: "Name the control under my pointer"
        case .window: "Read the window in front"
        case .controls: "Count the controls for 30 seconds"
        case .circle: "Circle the control under my pointer"
        case .press: "Press the control under my pointer"
        case .type: "Type into a scratch document"
        }
    }
}

/// How reading a window for an approval went. It holds nothing of what was read.
public struct WindowLook: Sendable, Equatable {
    public enum End: Sendable { case whole, tooLong, tooMuch, noAnswer, password }
    public let parts: Int, seconds: Double, end: End
    public init(parts: Int, seconds: Double, end: End) { (self.parts, self.seconds, self.end) = (parts, seconds, end) }

    public var words: String {
        let how =
            switch end {
            case .whole: "read to its end"
            case .tooLong: "not read to its end, because it takes too long"
            case .tooMuch: "not read to its end, because it holds too much"
            case .noAnswer: "not read to its end, because a part of it did not answer"
            case .password: "not read, because a password is being typed"
            }
        return "\(parts) parts in \(seconds.formatted(.number.precision(.fractionLength(2)).locale(Locale(identifier: "en")))) seconds, \(how)"
    }
}

/// How often every control on the screen could be listed. Only numbers: it holds no name of a control or an app.
public struct ControlCount: Sendable, Equatable {
    private var sizes: [Int] = []
    private var times: [UInt64] = []
    private var gaps: [ControlReadingEnd.Gap: Int] = [:]
    /// Lists that belong to a picture, because the screen stayed the same for long enough.
    public private(set) var fitting = 0

    public init() {}

    public mutating func add(_ end: ControlReadingEnd) {
        switch end {
        case .whole(let list):
            sizes.append(list.controls.count)
            times.append(list.ended - min(list.began, list.ended))
        // It only made room for something else.
        case .none(.stopped): break
        case .none(let gap): gaps[gap, default: 0] += 1
        }
    }
    public mutating func addFitting() { fitting += 1 }

    public var words: String {
        let all = sizes.count + gaps.values.reduce(0, +)
        guard all > 0 else { return "The controls were never read. Are Screen Recording and Accessibility allowed?" }
        let why = ControlReadingEnd.Gap.allCases.compactMap { gap in gaps[gap].map { "\($0) \(gap.words)" } }
        let middle = sizes.isEmpty ? "" : " Usually \(Self.middle(sizes)) controls in \(Self.middle(times)) ms, at most \(times.max() ?? 0) ms."
        return "\(sizes.count) of \(all) lists were complete, and \(fitting) fitted a picture.\(middle)"
            + (why.isEmpty ? "" : " Not complete: " + why.joined(separator: ", ") + ".")
    }

    private static func middle<Number: Comparable>(_ numbers: [Number]) -> Number { numbers.sorted()[numbers.count / 2] }
}

extension ControlReadingEnd.Gap {
    var words: String {
        switch self {
        case .notAllowed: "without permission"
        case .slow: "too slow"
        case .many: "with too many controls"
        case .password: "with a password field"
        case .hidden: "with a part of a hidden app"
        case .silent: "without an answer"
        case .undescribed: "with something that no app describes"
        case .moved: "with a window that moved"
        case .stopped: "stopped"
        }
    }
}

public enum WindowCheck: Sendable, Equatable {
    case nothing, hidden
    case read(app: String, WindowLook)
}

/// Lets the person check each real part by hand, before there is a server to connect to.
@MainActor public protocol TryingOut: AnyObject {
    var outcome: String { get }
    var picture: CGImage? { get }
    var isBusy: Bool { get }
}
