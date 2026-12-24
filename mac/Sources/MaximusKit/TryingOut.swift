import CoreGraphics

public enum TryOutStep: String, CaseIterable, Sendable, Identifiable {
    case look, listen, read, circle, press, type
    public var id: String { rawValue }
    public var words: String {
        switch self {
        case .look: "Take pictures for 3 seconds"
        case .listen: "Listen for 5 seconds"
        case .read: "Name the control under my pointer"
        case .circle: "Circle the control under my pointer"
        case .press: "Press the control under my pointer"
        case .type: "Type into a scratch document"
        }
    }
}

/// Lets the person check each real part by hand, before there is a server to connect to.
@MainActor public protocol TryingOut: AnyObject {
    var outcome: String { get }
    var picture: CGImage? { get }
    var isBusy: Bool { get }
}
