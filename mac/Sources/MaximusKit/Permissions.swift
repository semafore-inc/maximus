import Foundation

public enum Permission: String, Sendable, CaseIterable, Identifiable {
    case screen, accessibility, microphone
    public var id: String { rawValue }

    public var systemName: String {
        switch self {
        case .screen: "Screen Recording"
        case .accessibility: "Accessibility"
        case .microphone: "Microphone"
        }
    }

    /// What helps if macOS allowed it once and refuses it now. An entry there belongs to one signature of the app. For a copy
    /// with another one its switch does nothing, and only a new entry helps. The list of microphones has no minus button.
    public var renewal: String {
        self == .microphone
            ? "Turn on the switch next to Maximus in System Settings, under Microphone."
            : "Turning its switch off and on does not help then. In System Settings, under \(systemName), select Maximus in the list, press the minus button, and then allow it again."
    }
}

public enum PermissionState: Sendable, Equatable { case allowed, notYet, refused }

@MainActor public protocol PermissionAsking: AnyObject {
    func state(_ permission: Permission) -> PermissionState
    func ask(_ permission: Permission)
    func openSettings(_ permission: Permission)
}

/// For tests. Never shows a system question.
@MainActor public final class FakePermissions: PermissionAsking {
    public var states: [Permission: PermissionState]
    public private(set) var asked: [Permission] = []
    public init(_ states: [Permission: PermissionState] = [:]) { self.states = states }
    public func state(_ permission: Permission) -> PermissionState { states[permission] ?? .notYet }
    public func ask(_ permission: Permission) { asked.append(permission) }
    public func openSettings(_ permission: Permission) {}
}
