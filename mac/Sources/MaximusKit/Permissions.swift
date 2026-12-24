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
    public var why: String {
        switch self {
        case .screen: "Maximus needs to see the screen to find the controls in your apps. It looks only while there is a request."
        case .accessibility: "This lets Maximus click and type for you, and read which button it is about to press."
        case .microphone: "This lets you talk to Maximus. It listens only while the bar says “Mic on”."
        }
    }
    /// What still works when the person says no.
    public var without: String {
        switch self {
        case .screen: "Without it, Maximus cannot see your apps. You can still use the practice window."
        case .accessibility: "Without it, Maximus can still explain and point. You do the clicking."
        case .microphone: "Without it, you type. Everything else works the same."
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
