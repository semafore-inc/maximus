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
}

public enum PermissionState: Sendable, Equatable { case allowed, notYet, refused }

@MainActor public protocol PermissionAsking: AnyObject {
    func state(_ permission: Permission) -> PermissionState
    func ask(_ permission: Permission)
    func openSettings(_ permission: Permission)
}

/// For tests and the demo. Never shows a system question.
@MainActor public final class FakePermissions: PermissionAsking {
    public var states: [Permission: PermissionState]
    public private(set) var asked: [Permission] = []
    public init(_ states: [Permission: PermissionState] = [:]) { self.states = states }
    public func state(_ permission: Permission) -> PermissionState { states[permission] ?? .notYet }
    public func ask(_ permission: Permission) { asked.append(permission) }
    public func openSettings(_ permission: Permission) {}
}
