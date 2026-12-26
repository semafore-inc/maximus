import AppKit
import Foundation
import MaximusKit
import Observation

/// Stands where the server will be. Each button plays one small request through the real core and the real computer, so
/// the person can check a part by hand. Nothing leaves this Mac.
@MainActor @Observable public final class TryOutLink: ServerLink, TryingOut {
    public private(set) var outcome = "Nothing tried yet."
    public private(set) var picture: CGImage?
    public private(set) var isBusy = false

    @ObservationIgnored public var onEvent: ((ServerEvent) -> Void)?
    @ObservationIgnored public weak var session: Session? {
        // Nothing of the screen is kept while a password is being typed.
        didSet { session?.onPassword = { [weak self] in self?.forgetPicture() } }
    }
    @ObservationIgnored private let reader: any TargetReading
    @ObservationIgnored private let clock: any SessionClock
    @ObservationIgnored private let pointer: @MainActor () -> ScreenPoint?
    public typealias WindowChecking = @MainActor (@escaping @MainActor (WindowCheck) -> Void) -> Void
    @ObservationIgnored private let checkWindow: WindowChecking
    @ObservationIgnored private var epoch = 0
    @ObservationIgnored private var task = ""
    @ObservationIgnored private var ask = 0
    @ObservationIgnored private var action = ""
    @ObservationIgnored private var pictures = 0
    @ObservationIgnored private var areas = 0
    @ObservationIgnored private var samples = 0
    /// How many words each sentence had. The words themselves are not kept.
    @ObservationIgnored private var words: [String: Int] = [:]
    @ObservationIgnored private var peak: Float = 0
    @ObservationIgnored private var lastFrame = 0
    /// Nothing while the controls are not being counted.
    @ObservationIgnored private var count: ControlCount?

    public init(
        reader: any TargetReading, clock: any SessionClock, checkWindow: @escaping WindowChecking = { $0(.nothing) },
        pointer: @escaping @MainActor () -> ScreenPoint?
    ) {
        self.checkWindow = checkWindow
        self.reader = reader
        self.clock = clock
        self.pointer = pointer
    }

    public func connect() {
        onEvent?(.connection(up: true))
        onEvent?(.ready(ready([:])))
    }
    private func ready(_ fields: [String: JSONValue]) -> JSONValue {
        .object(fields.merging(["v": 1, "epoch": .number(Double(max(epoch, 1))), "resumed": true, "words": true]) { $1 })
    }
    public func disconnect() {
        count = nil
        isBusy = false
        forgetPicture()
    }
    /// It may show an app that the person has hidden since.
    public func forgetPicture() { picture = nil }

    private func run(_ step: TryOutStep) {
        guard !isBusy else { return }
        isBusy = true
        task = UUID().uuidString
        switch step {
        case .look: look()
        case .listen: listen()
        case .read, .circle, .press:
            outcome = "Put the pointer over a control in another app..."
            after(3000) { $0.aim(step) }
        case .window:
            outcome = "Click in a window of another app..."
            after(3000) { $0.readWindow() }
        case .controls:
            count = ControlCount()
            forgetPicture()
            outcome = "Use other apps as usual. Counting begins in 3 seconds..."
            after(3000) { $0.countControls() }
        case .type:
            outcome = "Click in an empty document in another app..."
            after(3000) { $0.aim(step) }
        }
    }

    private func look() {
        pictures = 0
        areas = 0
        picture = nil
        send(state: "working", title: "Looking at the screen")
        after(3000) { link in
            link.end("\(link.pictures) pictures, \(link.areas) changed areas. A still screen sends few.")
        }
    }

    private func listen() {
        samples = 0
        words = [:]
        peak = 0
        session?.setMicrophone(on: true)
        after(5000) { link in
            link.session?.setMicrophone(on: false)
            if link.session?.sendsWords == true { return link.end("Your Mac understood \(link.words.values.reduce(0, +)) words. No sound was sent.") }
            link.end("\(link.samples) samples, loudest \(Int(link.peak * 100))%. About 80000 is right for 5 seconds.")
        }
    }

    /// Asks for the names as a server would, so that it counts what a server would get.
    private func countControls() {
        outcome = "Counting..."
        askForNames(true)
        send(state: "working", title: "Counting the controls")
        after(30_000) { link in link.end((link.count ?? ControlCount()).words) }
    }

    private func askForNames(_ on: Bool) {
        onEvent?(.ready(ready(["names": .bool(on)])))
    }

    /// Hears how each reading of the controls ended, and keeps only numbers.
    func read(_ end: ControlReadingEnd) { count?.add(end) }

    private func readWindow() {
        outcome = "Reading the window..."
        let started = task
        checkWindow { [weak self] check in
            guard let self, isBusy, task == started else { return }
            switch check {
            case .nothing: end("No window of another app could be read. Is Accessibility allowed?")
            case .hidden: end("You hid that app, so Maximus stays out of it.")
            case .read(let app, let look): end("\(app): \(look.words). Nothing in it was pressed.")
            }
        }
    }

    private func aim(_ step: TryOutStep) {
        let point = step == .type ? nil : pointer()
        guard step == .type || point != nil else { return end("The pointer is not on the main display.") }
        let check = TargetCheck(id: "try", display: 1, point: point, target: nil)
        reader.read(check) { [weak self] reading in
            guard let self else { return }
            let at = reading.at
            guard at != .hidden else { return end("You hid that app, so Maximus stays out of it.") }
            guard at.found else { return end("No control could be read there. Is Accessibility allowed?") }
            let part = reading.browserUI == true ? " (part of the browser itself)" : ""
            let name = "“\(at.label)”, \(at.role), in \(at.app)\(part)"
            guard step != .read else { return end(name + (at.secure == false ? "" : ". It counts as secret, so it is left to you")) }
            send(state: "working", title: step == .press ? "Pressing \(at.label)" : step == .type ? "Typing" : "Showing \(at.label)")
            action = UUID().uuidString
            var fields: [String: JSONValue] = [
                "id": .string(action), "frame": .number(Double(lastFrame)), "display": 1, "ask": .number(Double(ask)),
            ]
            if let point { fields.merge(["x": .number(point.x), "y": .number(point.y)]) { $1 } }
            let target = Target(label: at.label, role: at.role).json
            switch step {
            case .press: fields.merge(["kind": "click", "target": target]) { $1 }
            case .type: fields.merge(["kind": "type", "text": .string(Self.typed), "target": target]) { $1 }
            default: fields.merge(["kind": "circle", "w": 60, "h": 60, "text": .string(at.label)]) { $1 }
            }
            outcome = "Asked the core about \(name)."
            onEvent?(.action(marked(fields)))
        }
    }

    /// Long enough to notice where it goes, and to press Stop.
    static let typed = String(repeating: "Maximus typed this to try it out. ", count: 20)

    /// Closes the request too, so the screen is not left on.
    private func end(_ words: String) {
        if count != nil {
            count = nil
            askForNames(false)
        }
        send(state: "done", title: "")
        outcome = words
        isBusy = false
    }

    private func after(_ ms: UInt64, _ work: @escaping @MainActor (TryOutLink) -> Void) {
        let started = task
        clock.at(clock.nowMs + ms) { [weak self] in
            guard let self, isBusy, task == started else { return }
            work(self)
        }
    }

    private func send(state: String, title: String) {
        onEvent?(.task(marked(["state": .string(state), "title": .string(title), "ask": .number(Double(ask))])))
    }

    private func marked(_ fields: [String: JSONValue]) -> JSONValue {
        .object(fields.merging(["v": 1, "epoch": .number(Double(max(epoch, 1))), "task": .string(task), "rev": 1]) { mine, _ in mine })
    }

    public func send(track: String, payload: JSONValue) {
        epoch = max(epoch, payload["epoch"]?.int ?? epoch)
        switch track {
        case "maximus.result" where payload["id"]?.string == action:
            end("The core's answer: \(payload["status"]?.string ?? "none").")
        case "maximus.control" where payload["event"] == "stop":
            session?.setMicrophone(on: false)
            forgetPicture()
            end("Stopped.")
        case "maximus.control" where payload["event"] == "asked": ask = payload["ask"]?.int ?? ask
        case "maximus.words": words[payload["utterance"]?.string ?? ""] = (payload["text"]?.string ?? "").split(separator: " ").count
        case "maximus.names": count?.addFitting()
        case "maximus.typed":
            ask = payload["ask"]?.int ?? ask
            if let step = TryOutStep.allCases.first(where: { $0.words == payload["text"]?.string }) { return run(step) }
            task = UUID().uuidString
            // The core only shows an answer from the task that it works on.
            send(state: "working", title: "")
            onEvent?(.say(marked(["text": "There is no server yet, so I cannot answer. Settings has things to try."])))
            send(state: "done", title: "")
        default: break
        }
    }

    public func send(_ frame: CapturedFrame) {
        lastFrame = frame.number
        pictures += 1
        areas += frame.changed.count
        // While counting, the person works in other apps for a while, so nothing of it is kept.
        if count == nil { picture = frame.image }
    }

    /// Nothing waits here. The last picture is only shown in Settings, and goes away by itself where it has to.
    public func drop(_ why: Dropping) {}

    public func send(samples: [Float]) {
        self.samples += samples.count
        peak = max(peak, samples.map(abs).max() ?? 0)
    }
}
