import CoreGraphics
import Foundation
import MaximusKit

/// Reads and presses the practice window's controls by calling it directly. Sends no events and touches no other app.
@MainActor public final class PracticeComputer: TargetReading, InputPerforming {
    public let world: PracticeWorld
    private let clock: any SessionClock
    private var round = 0
    /// Answers for typing that is still going on.
    private var typing: StepReply?
    /// Every action that reached the world, for tests.
    public private(set) var performed: [Action] = []
    public private(set) var releases = 0
    /// Typing that was cut short, and what is left of it.
    public private(set) var unfinished: [String: String] = [:]

    public init(world: PracticeWorld, clock: any SessionClock) {
        self.world = world
        self.clock = clock
    }

    public func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) {
        // There are no other apps in here to open.
        reply(check.app == nil ? reading(at: check.point) : .nothing)
    }

    public func reading(at point: ScreenPoint?) -> ControlReading {
        guard let control = point.map({ world.control(at: $0) }) ?? world.focus.flatMap(world.control) else {
            return .nothing
        }
        return ControlReading(
            at: Place(found: true, label: control.label, role: control.role, secure: control.secure, app: "Practice window"),
            window: world.tab.rawValue, identity: ControlIdentity(process: 0, element: control.id), context: world.context(for: control))
    }

    public func perform(_ action: Action, expecting: ControlReading?, reply: StepReply) {
        guard let expecting, reading(at: action.point) == expecting else { return reply(.failed("the control changed")) }
        switch action.kind {
        case .click:
            guard let point = action.point, let control = world.control(at: point) else { return reply(.failed("nothing there")) }
            performed.append(action)
            world.press(control.id)
            reply(.done)
        case .type:
            guard let focus = world.focus else { return reply(.failed("nothing has the focus")) }
            performed.append(action)
            typing = reply
            type(action, Array(action.text ?? ""), into: focus, round: round)
        default: reply(.failed("the practice window cannot do this"))
        }
    }

    public func releaseAll() {
        round += 1
        releases += 1
        let reply = typing
        typing = nil
        reply?(.cut(partial: true))
    }

    /// A few letters at a time, so that Stop and a takeover can cut it short.
    private func type(
        _ action: Action, _ rest: [Character], into focus: String, round started: Int
    ) {
        unfinished[action.id] = rest.isEmpty ? nil : String(rest)
        guard round == started else { return }
        guard !rest.isEmpty else {
            let reply = typing
            typing = nil
            reply?(.done)
            return
        }
        world.set((world.text[focus] ?? "") + String(rest.prefix(3)), for: focus)
        unfinished[action.id] = String(rest.dropFirst(3))
        clock.at(clock.nowMs + 25) { [weak self] in
            guard let self, round == started else { return }
            type(action, Array(rest.dropFirst(3)), into: focus, round: started)
        }
    }
}

/// Gives one small made-up picture when asked to look. The real screen is never touched.
@MainActor public final class FakeScreen: ScreenCapturing {
    public var onFrame: ((CapturedFrame) -> Void)?
    public var onFailure: ((CaptureFailure) -> Void)?
    public var onMissing: (() -> Void)?
    public private(set) var isOn = false
    private var number = 0
    public init() {}

    public func start() {
        isOn = true
        give()
    }
    public func stop() { isOn = false }
    /// The sharp views that were asked for.
    public private(set) var detailAsks: [(part: ScreenPart, display: Int)] = []
    /// When true, a sharp view only comes when the test says so.
    public var holdsDetails = false
    private var heldDetails: [() -> Void] = []
    public func detail(of part: ScreenPart, display: Int, reply: @escaping @MainActor (CGImage?) -> Void) {
        detailAsks.append((part, display))
        let give = { reply(Self.picture(shade: 0.2, size: 16)) }
        if holdsDetails { heldDetails.append(give) } else { give() }
    }
    public func finishDetails() {
        let all = heldDetails
        heldDetails = []
        all.forEach { $0() }
    }
    /// The displays that steps named, in their order.
    public private(set) var turnedTo: [Int] = []
    public func show(display: Int) { turnedTo.append(display) }

    /// Also lets a test send a picture that was already on its way when capture stopped.
    /// - Parameter ms: when it was taken, on the device's clock.
    public func give(takenAt ms: UInt64? = nil, display: Int = 1) {
        number += 1
        guard let image = Self.picture(shade: Double(number % 10) / 10) else { return }
        onFrame?(CapturedFrame(number: number, display: display, image: image, changed: [], isFull: true, takenAt: ms))
    }

    public static func picture(shade: Double, size: Int = 8) -> CGImage? {
        let context = CGContext(
            data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: size * 4,
            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        context?.setFillColor(CGColor(gray: shade, alpha: 1))
        context?.fill(CGRect(x: 0, y: 0, width: size, height: size))
        return context?.makeImage()
    }
}

/// Never opens the microphone. The script supplies the words.
@MainActor public final class FakeMicrophone: MicrophoneCapturing {
    public var onSamples: (([Float]) -> Void)?
    public var onFailure: ((String) -> Void)?
    public var onGap: (() -> Void)?
    public private(set) var isOn = false
    public init() {}
    public func start() { isOn = true }
    public func stop() { isOn = false }

    /// Made-up sound: a moment of quiet and then a loud hum, as when someone begins to speak.
    public static let newSpeech = [Float](repeating: 0, count: 17_600) + hum(3200)
    public static func hum(_ count: Int, loudness: Float = 0.3) -> [Float] { (0..<count).map { $0 % 40 < 20 ? loudness : -loudness } }

    public func hear(_ samples: [Float] = newSpeech) { if isOn { onSamples?(samples) } }
}
