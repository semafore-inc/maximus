import Foundation

public enum Destination: Codable, Sendable, Hashable {
    case notChosen
    case semafore
    case server(address: String)
    case thisMac

    public var name: String {
        switch self {
        case .notChosen: "nowhere yet"
        case .semafore: "Semafore"
        case .server(let address): address.isEmpty ? "your server" : address
        case .thisMac: "this Mac"
        }
    }
}

public enum ActionSpeed: String, Codable, Sendable, CaseIterable {
    case deliberate, balanced, fast
    /// How long the cursor takes to reach a control. Every click waits for it.
    public var travelMs: UInt64 {
        switch self {
        case .deliberate: 400
        case .balanced: 90
        case .fast: 0
        }
    }
}

/// Whether a click in another app is done by that app itself where it can be, so that it does not come to the front and the
/// keyboard stays where it is. `automatic`: only while the person writes to Maximus. `never`: always with the mouse.
public enum KeepFocus: String, Codable, Sendable, CaseIterable { case automatic, always, never }

public enum TextSize: String, Codable, Sendable, CaseIterable {
    case standard, large, larger
    public var scale: Double {
        switch self {
        case .standard: 1
        case .large: 1.2
        case .larger: 1.45
        }
    }
}

public enum BarCorner: String, Codable, Sendable, CaseIterable {
    case left, centre, right

    /// Where the bar settles after a drag: the nearest of its three places.
    public static func nearest(to x: Double, in width: Double) -> BarCorner {
        guard width > 0 else { return .centre }
        return x < width / 3 ? .left : x > width * 2 / 3 ? .right : .centre
    }

    public func moved(by step: Int) -> BarCorner {
        let all = Self.allCases
        let index = (all.firstIndex(of: self) ?? 1) + step
        return all[min(max(index, 0), all.count - 1)]
    }
}

public struct Shortcut: Codable, Sendable, Hashable, Identifiable {
    public let id: String
    public let words: String
    public let keyCode: UInt32
    /// Carbon's modifier flags, which the hot key registration takes.
    public let modifiers: UInt32

    public static let controlSpace = Shortcut(id: "control-space", words: "Control + Space", keyCode: 49, modifiers: 0x1000)
    public static let optionSpace = Shortcut(id: "option-space", words: "Option + Space", keyCode: 49, modifiers: 0x0800)
    public static let shiftOptionSpace = Shortcut(
        id: "shift-option-space", words: "Shift + Option + Space", keyCode: 49, modifiers: 0x0A00)
    public static let choices = [controlSpace, optionSpace, shiftOptionSpace]
}

public struct AppSettings: Codable, Sendable, Equatable {
    public var destination = Destination.notChosen
    /// For the server in this app. Any other server has a model of its own.
    public var model = ModelChoice.usual
    public var usdPerDay = DailyLimit.usual
    public var shortcut = Shortcut.controlSpace
    public var instructions = ""
    public var actionSpeed = ActionSpeed.balanced
    public var keepFocus = KeepFocus.automatic
    public var corner = BarCorner.centre
    /// On top of the text size set in System Settings.
    public var textSize = TextSize.standard
    /// Bundle identifiers whose windows are removed from every picture.
    public var hiddenApps: [String] = []
    public var requestWaitMs = 10_000
    public var requestIdleMs = 60_000
    public var finishedSetup = false
    /// Whether Maximus listens as soon as it runs. Whoever never pressed the button gets this, also after an update.
    public var microphoneOn = true
    /// This Mac had what it needs to turn speech into text, so the person was told that the sound never leaves it. Only their own choice
    /// ends that.
    public var soundStaysHere = false

    /// Whether Maximus sees the screen for as long as it is open, and not only during a request. Only `isLive` counts.
    public var liveScreen = false
    /// This choice was shown to the person in plain words. Nobody gets the live view without it.
    public var askedLiveScreen = false
    /// The person paused every picture. It stays so when the app starts again.
    public var screenPaused = false
    /// How long the hosted Maximus stays connected after its last use. No view offers it.
    public var stayConnectedMs = 300_000

    /// How long after the person's last move or key in another app work goes on. Not saved, or an old file would bring back an old value.
    static let resumeAfterMs = Int(PauseTimes.afterPointerMs)
    /// How long typing that came from an unfinished sentence waits for the rest of it. Never felt, because the person still speaks.
    static let editWaitMs = 400

    public init() {}

    /// The live view, as the contract allows it: chosen by the person, and not before the end of setup.
    public var isLive: Bool { liveScreen && askedLiveScreen && finishedSetup }

    /// What the core needs to know.
    public var core: JSONValue {
        [
            "resume_after_ms": .number(Double(Self.resumeAfterMs)), "edit_wait_ms": .number(Double(Self.editWaitMs)),
            "request_wait_ms": .number(Double(requestWaitMs)), "request_idle_ms": .number(Double(requestIdleMs)),
            "view": .string((isLive ? Sending.View.live : .request).rawValue),
            "instructions": .string(Instructions.usable(instructions)),
        ]
    }

    // A settings file from an older version may lack newer fields. Each missing or unreadable one takes its default.
    public init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: CodingKeys.self)
        func read<T: Decodable>(_ key: CodingKeys, _ fallback: T) -> T {
            (try? box.decodeIfPresent(T.self, forKey: key)) ?? fallback
        }
        let base = AppSettings()
        destination = read(.destination, base.destination)
        model = read(.model, base.model).usable
        usdPerDay = DailyLimit.usable(read(.usdPerDay, base.usdPerDay))
        shortcut = read(.shortcut, base.shortcut)
        instructions = read(.instructions, base.instructions)
        actionSpeed = read(.actionSpeed, base.actionSpeed)
        keepFocus = read(.keepFocus, base.keepFocus)
        corner = read(.corner, base.corner)
        textSize = read(.textSize, base.textSize)
        hiddenApps = read(.hiddenApps, base.hiddenApps)
        requestWaitMs = read(.requestWaitMs, base.requestWaitMs)
        requestIdleMs = read(.requestIdleMs, base.requestIdleMs)
        finishedSetup = read(.finishedSetup, base.finishedSetup)
        microphoneOn = read(.microphoneOn, base.microphoneOn)
        soundStaysHere = read(.soundStaysHere, base.soundStaysHere)
        liveScreen = read(.liveScreen, base.liveScreen)
        askedLiveScreen = read(.askedLiveScreen, base.askedLiveScreen)
        screenPaused = read(.screenPaused, base.screenPaused)
        stayConnectedMs = read(.stayConnectedMs, base.stayConnectedMs)
    }
}

@MainActor public protocol SettingsStoring: AnyObject {
    func load() -> AppSettings
    func save(_ settings: AppSettings)
}

@MainActor public final class MemorySettings: SettingsStoring {
    private var settings: AppSettings
    public init(_ settings: AppSettings = AppSettings()) { self.settings = settings }
    public func load() -> AppSettings { settings }
    public func save(_ settings: AppSettings) { self.settings = settings }
}

@MainActor public final class SavedSettings: SettingsStoring {
    private let defaults: UserDefaults
    private let key = "settings"
    private let isOverridden: Bool
    /// Only what was saved counts. A launch argument such as `-settings` must not be able to turn anything on.
    public init(_ defaults: UserDefaults = .standard, launchArguments: [String: Any]? = nil) {
        self.defaults = defaults
        isOverridden = (launchArguments ?? defaults.volatileDomain(forName: UserDefaults.argumentDomain))[key] != nil
    }
    public func load() -> AppSettings {
        guard !isOverridden, let data = defaults.data(forKey: key) else { return AppSettings() }
        return (try? JSONDecoder().decode(AppSettings.self, from: data)) ?? AppSettings()
    }
    public func save(_ settings: AppSettings) {
        if let data = try? JSONEncoder().encode(settings) { defaults.set(data, forKey: key) }
    }
}
