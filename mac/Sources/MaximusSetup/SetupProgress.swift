import Foundation
import MaximusKit

/// The four steps of setup. Everything else is in Settings, or comes up when it is first needed.
public enum SetupStep: String, CaseIterable, Codable, Sendable {
    case connect, screen, accessibility, microphone

    /// Setup had ten pages once, and somebody can have been in the middle of them. Whoever had not chosen a server yet begins
    /// at the front, because what is sent and how to stop it is said on the way. A name from a newer version does the same.
    init(saved name: String) {
        self =
            switch name {
            case "screen", "hiddenApps", "view": .screen
            case "accessibility": .accessibility
            case "firstTask": .microphone
            default: .connect
            }
    }

    public init(from decoder: any Decoder) throws {
        self.init(saved: try decoder.singleValueContainer().decode(String.self))
    }

    var permission: Permission? {
        switch self {
        case .screen: .screen
        case .accessibility: .accessibility
        case .microphone: .microphone
        default: nil
        }
    }

    init(_ permission: Permission) {
        self =
            switch permission {
            case .screen: .screen
            case .accessibility: .accessibility
            case .microphone: .microphone
            }
    }

    func moved(by count: Int) -> SetupStep? {
        let all = Self.allCases
        guard let index = all.firstIndex(of: self), all.indices.contains(index + count) else { return nil }
        return all[index + count]
    }
}

/// What setup remembers, so that it can go on after the app was opened again.
public struct SetupProgress: Codable, Equatable, Sendable {
    /// The open page. Nothing if setup is not open.
    var step: SetupStep?
    var asked: Set<Permission> = []
    /// What macOS allowed at the last look. A permission in here that is off now was taken back.
    var allowed: Set<Permission> = []
    /// Losses that the person was told about.
    var told: Set<Permission> = []
    /// Apps that were suggested once. They are not ticked a second time.
    var offered: Set<String> = []

    public init() {}
}

extension Permission: Codable {}

@MainActor public protocol ProgressStoring: AnyObject {
    func load() -> SetupProgress
    func save(_ progress: SetupProgress)
}

@MainActor public final class MemoryProgress: ProgressStoring {
    private var progress = SetupProgress()
    public init() {}
    public func load() -> SetupProgress { progress }
    public func save(_ progress: SetupProgress) { self.progress = progress }
}

@MainActor public final class SavedProgress: ProgressStoring {
    private let defaults: UserDefaults
    private let key = "setup"
    public init(_ defaults: UserDefaults = .standard) { self.defaults = defaults }
    public func load() -> SetupProgress {
        defaults.data(forKey: key).flatMap { try? JSONDecoder().decode(SetupProgress.self, from: $0) } ?? SetupProgress()
    }
    public func save(_ progress: SetupProgress) {
        if let data = try? JSONEncoder().encode(progress) { defaults.set(data, forKey: key) }
    }
}
