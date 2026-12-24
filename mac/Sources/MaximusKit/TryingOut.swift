import CoreGraphics
import Foundation

public enum TryOutStep: String, CaseIterable, Sendable, Identifiable {
    case look, listen, read, window, circle, press, type
    public var id: String { rawValue }
    public var words: String {
        switch self {
        case .look: "Take pictures for 3 seconds"
        case .listen: "Listen for 5 seconds"
        case .read: "Name the control under my pointer"
        case .window: "Read the window in front"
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
