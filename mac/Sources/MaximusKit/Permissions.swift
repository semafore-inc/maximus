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
    /// - Parameter app: the name that macOS shows in its list.
    public func renewal(for app: String) -> String {
        let turnOn = "Turn on the switch next to “\(app)” in System Settings, under \(systemName)."
        guard self != .microphone else { return turnOn }
        return turnOn + " Is it on already? Then it belongs to an older copy, and turning it off and on does not help: select “\(app)” in the list, press the minus button, and allow it again."
    }
}

public enum PermissionState: Sendable, Equatable { case allowed, notYet, refused }

@MainActor public protocol PermissionAsking: AnyObject {
    func state(_ permission: Permission) -> PermissionState
    func ask(_ permission: Permission)
    func openSettings(_ permission: Permission)
    /// The name that macOS shows for this app in its lists.
    var appName: String { get }
}

extension PermissionAsking {
    /// macOS has an app in its list only once the app has asked, and after the person removed it there, it has to ask again. So
    /// nobody is sent to a list without asking first, whatever happened before.
    public func askAndOpenSettings(_ permission: Permission) {
        let isFirst = state(permission) == .notYet
        ask(permission)
        // The microphone has no switch before the person answered macOS, and that question is all they need.
        if permission == .microphone, isFirst { return }
        openSettings(permission)
    }
}

/// For tests. Never shows a system question.
@MainActor public final class FakePermissions: PermissionAsking {
    public var states: [Permission: PermissionState]
    public private(set) var asked: [Permission] = []
    /// Everything in its order, such as "ask screen" and "open screen".
    public private(set) var calls: [String] = []
    public var appName = "Maximus"
    public init(_ states: [Permission: PermissionState] = [:]) { self.states = states }
    public func state(_ permission: Permission) -> PermissionState { states[permission] ?? .notYet }
    public func ask(_ permission: Permission) {
        asked.append(permission)
        calls.append("ask \(permission.rawValue)")
    }
    public func openSettings(_ permission: Permission) { calls.append("open \(permission.rawValue)") }
}
