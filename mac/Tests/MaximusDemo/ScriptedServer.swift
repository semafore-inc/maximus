import Foundation
import MaximusKit
import Observation

/// Plays the story in place of a server and a model. It can only propose, like the real server: the core still decides.
@MainActor @Observable public final class ScriptedServer: ServerLink {
    public private(set) var caption = "A made-up window to practise in. Nothing here touches your other apps."
    public private(set) var chapter: Chapter?
    public private(set) var isPlaying = false
    public private(set) var finished: [String] = []
    /// Where the pretend person's pointer is, while the demo plays their part.
    public private(set) var personPointer: ScreenPoint?

    @ObservationIgnored public var onEvent: ((ServerEvent) -> Void)?
    /// Joined up by the demo, because the person's moves do not come from the server.
    @ObservationIgnored public var onPerson: ((PersonMove) -> Void)?
    /// True when nobody is watching, so the script answers every question too.
    @ObservationIgnored public var answersForPerson = false

    @ObservationIgnored private let world: PracticeWorld
    @ObservationIgnored private let computer: PracticeComputer
    @ObservationIgnored private let clock: any SessionClock
    @ObservationIgnored private var steps: [Step] = []
    @ObservationIgnored private var queue: [Chapter] = []
    @ObservationIgnored private var run = 0
    @ObservationIgnored private var isSpeaking = false
    @ObservationIgnored private var epoch = 1
    @ObservationIgnored private var task = 0
    @ObservationIgnored private var rev = 1
    @ObservationIgnored private var sent = 0
    /// The newest request the core told of. Every task and action names it.
    @ObservationIgnored private var newestAsk = 0
    /// What is being worked on, to repeat once the rest of the request was heard.
    @ObservationIgnored private var working: String?
    @ObservationIgnored private var repeating = 0
    /// The core closes a request when the server is silent for a minute.
    static let repeatMs: UInt64 = 20_000
    @ObservationIgnored private var lastFrame = 0
    @ObservationIgnored private var names: [String: String] = [:]
    @ObservationIgnored private var proposals: [String: [String: JSONValue]] = [:]
    @ObservationIgnored private var waitingFor: Set<String> = []
    @ObservationIgnored private var isStopStep = false
    @ObservationIgnored private var isAnswering = false

    /// For tests: what reached the server.
    @ObservationIgnored public private(set) var received: [(track: String, payload: JSONValue)] = []
    @ObservationIgnored public private(set) var pictures = 0
    @ObservationIgnored public private(set) var results: [String: String] = [:]

    public init(world: PracticeWorld, computer: PracticeComputer, clock: any SessionClock) {
        self.world = world
        self.computer = computer
        self.clock = clock
    }

    // MARK: Playing

    public func playAll(from id: String? = nil) {
        let start = Story.chapters.firstIndex { $0.id == id } ?? 0
        queue = Array(Story.chapters[start...])
        next()
    }

    public func play(_ chapter: Chapter) {
        queue = [chapter]
        next()
    }

    /// Ends the story where it is. The bar stays open.
    public func halt() {
        run += 1
        steps = []
        queue = []
        isPlaying = false
        isSpeaking = false
        working = nil
        personPointer = nil
    }

    private func next() {
        run += 1
        isSpeaking = false
        personPointer = nil
        guard !queue.isEmpty else {
            isPlaying = false
            return
        }
        let chapter = queue.removeFirst()
        self.chapter = chapter
        isPlaying = true
        world.reset(chapter.setUp)
        results = [:]
        names = [:]
        waitingFor = []
        task += 1
        rev = 1
        working = nil
        steps = chapter.steps
        advance(run)
    }

    private func advance(_ run: Int) {
        while run == self.run {
            guard !steps.isEmpty else {
                if let chapter { finished.append(chapter.id) }
                return next()
            }
            if let wait = carryOut(steps.removeFirst()) {
                return clock.at(clock.nowMs + wait) { [weak self] in self?.advance(run) }
            }
        }
    }

    /// Gives a time to wait before the next step, or nothing to go straight on.
    private func carryOut(_ step: Step) -> UInt64? {
        switch step {
        case .caption(let text): caption = text
        case .hear(let text, let ms): speak(text, overMs: ms)
        case .untilHeard:
            if isSpeaking { return again(step) }
        case .pause(let ms): return ms
        case .task(let title, let state, let changed):
            if changed { rev += 1 }
            tellTask(title, state: state)
        case .act(let name, let fields):
            // One at a time, so a step that was cut short can be finished before the next one.
            guard waitingFor.isEmpty else { return again(step) }
            propose(name, fields, epoch: epoch)
        case .late(let name, let fields): propose(name, fields, epoch: epoch - 1)
        case .until(let wanted):
            if !wanted.allSatisfy({ results[$0] != nil }) { return again(step) }
        case .say(let text): onEvent?(.say(marked(["text": .string(text)], epoch: epoch, rev: nil)))
        case .person(let move): play(move)
        case .connection(let up): onEvent?(.connection(up: up))
        case .ifDone(let name, let then, let otherwise): steps = (results[name] == "done" ? then : otherwise) + steps
        }
        return nil
    }

    /// Tries the step again a little later. The core may be asking the person something, which takes as long as it takes.
    private func again(_ step: Step) -> UInt64 {
        steps.insert(step, at: 0)
        answerForPerson()
        return 40
    }

    /// Long enough to see the card first.
    static let readingMs: UInt64 = 900

    private func answerForPerson() {
        guard answersForPerson, !isAnswering, isAsking() else { return }
        isAnswering = true
        let started = run
        clock.at(clock.nowMs + Self.readingMs) { [weak self] in
            guard let self else { return }
            isAnswering = false
            if run == started { onPerson?(.sayYes) }
        }
    }

    private func play(_ move: PersonMove) {
        switch move {
        case .takeOver:
            let start = personPointer ?? ScreenPoint(x: 560, y: 560)
            personPointer = ScreenPoint(x: start.x - 60, y: start.y + 50)
        case .stop:
            isStopStep = true
        default: break
        }
        onPerson?(move)
        isStopStep = false
    }

    /// The person begins to speak. After a stop, the session waits for sound before it takes any words.
    @ObservationIgnored public var onSpeak: (() -> Void)?

    /// So a scripted yes is never given before the question is on the screen.
    @ObservationIgnored public var isAsking: () -> Bool = { false }

    /// The id the core knows a named step by.
    public func id(of name: String) -> String? { names.first { $0.value == name }?.key }

    private func speak(_ text: String, overMs: UInt64) {
        let words = text.split(separator: " ").map(String.init)
        let started = run
        isSpeaking = true
        onSpeak?()
        onEvent?(.speech(.started, text: ""))
        for index in words.indices {
            clock.at(clock.nowMs + overMs * UInt64(index + 1) / UInt64(words.count)) { [weak self] in
                guard let self, run == started, isSpeaking else { return }
                onEvent?(.speech(.partial, text: words[...index].joined(separator: " ")))
            }
        }
        clock.at(clock.nowMs + overMs + 350) { [weak self] in
            guard let self, run == started, isSpeaking else { return }
            isSpeaking = false
            onEvent?(.speech(.ended, text: text))
            heard()
        }
    }

    // MARK: Messages

    private func tellTask(_ title: String, state: String) {
        working = state == "working" ? title : nil
        let fields: [String: JSONValue] = [
            "state": .string(state), "title": .string(title), "ask": .number(Double(newestAsk)),
        ]
        onEvent?(.task(marked(fields, epoch: epoch, rev: rev)))
        repeating += 1
        let turn = repeating
        guard working != nil else { return }
        clock.at(clock.nowMs + Self.repeatMs) { [weak self] in
            if let self, repeating == turn, let working { tellTask(working, state: "working") }
        }
    }

    /// Everything the person asked for so far is now taken into account, so the core is told.
    private func heard() {
        if let working { tellTask(working, state: "working") }
    }

    private func marked(_ fields: [String: JSONValue], epoch: Int, rev: Int?) -> JSONValue {
        var all = fields
        all["v"] = 1
        all["epoch"] = .number(Double(epoch))
        all["task"] = .string("practice-\(task)")
        all["rev"] = rev.map { .number(Double($0)) }
        return .object(all)
    }

    private func propose(_ name: String, _ fields: [String: JSONValue], epoch: Int) {
        sent += 1
        let id = "demo-\(sent)"
        names[id] = name
        proposals[id] = fields
        waitingFor.insert(id)
        var all = fields
        all["id"] = .string(id)
        all["frame"] = .number(Double(lastFrame))
        all["display"] = 1
        all["ask"] = .number(Double(newestAsk))
        onEvent?(.action(marked(all, epoch: epoch, rev: rev)))
    }

    public func connect() { onEvent?(.connection(up: true)) }
    public func disconnect() { halt() }

    public func send(track: String, payload: JSONValue) {
        received.append((track, payload))
        epoch = max(epoch, payload["epoch"]?.int ?? epoch)
        switch track {
        case "maximus.result": finish(payload)
        case "maximus.control" where payload["event"] == "stop":
            guard !isStopStep, isPlaying else { return isSpeaking = false }
            halt()
            caption = "You stopped it. Finished work stays. Press Play to start the story again."
        case "maximus.hello": payload["waiting"]?.array?.compactMap(\.string).forEach { waitingFor.remove($0) }
        case "maximus.control" where payload["event"] == "asked":
            newestAsk = payload["ask"]?.int ?? newestAsk
            if !isSpeaking { heard() }
        case "maximus.typed":
            newestAsk = payload["ask"]?.int ?? newestAsk
            answer(payload["text"]?.string ?? "")
        default: break
        }
    }

    private func finish(_ payload: JSONValue) {
        guard let id = payload["id"]?.string, let status = payload["status"]?.string, let name = names[id] else { return }
        waitingFor.remove(id)
        if status == "denied", !hasOwnEnding(for: name) { steps = Story.saidNo }
        guard status == "unknown" else { return results[name] = status }
        // It may have run, so look before trying again: only what is missing is typed.
        guard let left = computer.unfinished[id], var fields = proposals[id] else { return results[name] = "done" }
        fields["text"] = .string(left)
        propose(name, fields, epoch: epoch)
    }

    private func hasOwnEnding(for name: String) -> Bool {
        steps.contains { if case .ifDone(name, _, _) = $0 { true } else { false } }
    }

    /// A typed request plays the chapter it belongs to.
    private func answer(_ text: String) {
        let words = text.lowercased()
        halt()
        guard let chapter = Story.chapters.first(where: { $0.words.contains(where: words.contains) }) else {
            task += 1
            rev = 1
            tellTask("", state: "done")
            onEvent?(.say(marked(["text": "The practice window only knows the requests in its list."], epoch: epoch, rev: nil)))
            return
        }
        // Typed, so the script leaves out the part where the person talks.
        let quiet = chapter.steps.filter {
            switch $0 {
            case .hear, .untilHeard, .person(.talk): false
            default: true
            }
        }
        play(Chapter(
            id: chapter.id, title: chapter.title, request: chapter.request, words: chapter.words, setUp: chapter.setUp,
            steps: quiet))
    }

    public func send(_ frame: CapturedFrame) {
        pictures += 1
        lastFrame = frame.number
    }
    public func send(samples: [Float]) {}
    public func drop(_ why: Dropping) {}
}
