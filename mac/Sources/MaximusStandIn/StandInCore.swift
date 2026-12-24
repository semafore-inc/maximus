import Foundation
import MaximusKit

/// FOR TESTS AND THE DEMO ONLY. The real safety core is the Rust library in `core/`.
///
/// A small copy of the contract's rules, enough to pass `contract/fixtures/` and play the practice story. It is not
/// reviewed as a safety boundary, and it cannot give the permit that real input asks for.
public final class StandInCore: Core {
    private enum Stage: Equatable {
        case waiting(until: UInt64)
        case checking
        case approving(digest: String)
        case rechecking(digest: String)
        case performing
    }

    private struct Job {
        let action: Action
        var stage: Stage
        /// The number of its latest look, and when that look counts as failed.
        var look = 0
        var lookDue: UInt64 = .max
    }

    private struct TaskState {
        let id: String
        let rev: Int
        let state: String
        let title: String
        let ask: Int?
        var isFinished: Bool { ["done", "failed", "ignored"].contains(state) }
    }

    private var epoch = 1
    private var saidEpoch: Int?
    private var unreported: [String] = []
    private var task: TaskState?
    private var jobs: [Job] = []
    private var seen: Set<String> = []
    private var paused = false
    private var lastInput: UInt64 = 0
    private var speaking = false
    /// Only the person opens a request. While none is open, the server is ignored.
    private var isOpen = false
    /// The number of the newest request.
    private var ask = 0
    /// No task has come for the newest request yet, and when to stop waiting for one.
    private var isUnanswered = false
    private var answerDue: UInt64?
    private var online = true
    private var capturing = false
    private var lastEscape: UInt64?
    private var lastBar: CoreEffect?
    private var resumeAfter: UInt64
    private var editWait: UInt64
    private var requestWait: UInt64
    /// How long the server may be silent while a request is open.
    private var requestIdle: UInt64
    /// How long it has been silent so far, up to the last event.
    private var silent: UInt64 = 0
    private var lastEvent: UInt64 = 0
    private var idleWake: UInt64?
    private var looks = 0
    private static let lookLimit: UInt64 = 5000

    public init(settings: JSONValue = [:]) {
        resumeAfter = Self.milliseconds(settings, "resume_after_ms", 1500)
        editWait = Self.milliseconds(settings, "edit_wait_ms", 400)
        requestWait = Self.milliseconds(settings, "request_wait_ms", 10_000)
        requestIdle = Self.milliseconds(settings, "request_idle_ms", 60_000)
    }

    private static func milliseconds(_ json: JSONValue?, _ key: String, _ fallback: UInt64) -> UInt64 {
        json?[key]?.number.flatMap { $0 >= 0 ? UInt64($0) : nil } ?? fallback
    }

    public func handle(_ eventJSON: String, nowMs now: UInt64) -> String {
        guard let event = try? JSONValue(parsing: eventJSON), let name = event["event"]?.string else { return "[]" }
        // Time in which the server had nothing to say does not count.
        if isListening { silent += now - min(lastEvent, now) }
        lastEvent = now
        if ["task", "action", "say"].contains(name), event["message"].map(isCurrent) ?? false { silent = 0 }
        var out = effects(name, event, now)
        out += startNext(now) + watchSilence(now)
        if saidEpoch != epoch {
            saidEpoch = epoch
            out.append(.epoch(epoch))
        }
        let bar = barEffect()
        if bar != lastBar, name != "settings" {
            lastBar = bar
            out.append(bar)
        }
        return JSONValue.array(out.map(\.json)).text
    }

    private func effects(_ name: String, _ event: JSONValue, _ now: UInt64) -> [CoreEffect] {
        switch name {
        case "task": return onTask(event["message"])
        case "action": return onAction(event["message"], now)
        case "say":
            guard let message = event["message"], isCurrent(message), message["task"]?.string == task?.id, let text = message["text"]?.string else { return [] }
            return [.say(text)]
        case "target_checked": return onChecked(event, now)
        case "performed": return onPerformed(event)
        case "user_input": return onUserInput(now)
        case "speech":
            return onSpeech(event["state"]?.string ?? "ended", now)
        case "typed":
            guard online, let text = event["text"]?.string else { return [] }
            open()
            return [send("maximus.typed", ["text": .string(text), "ask": .number(Double(ask))])] + waitForAnswer(now) + captureNeeded()
        case "stop": return stop()
        case "escape":
            defer { lastEscape = now }
            guard let last = lastEscape, now - last <= 1000 else { return [] }
            return stop()
        case "resume":
            open()
            return (paused ? resume() : []) + [asked()] + waitForAnswer(now) + captureNeeded()
        case "approval": return onApproval(event, now)
        case "connection":
            silent = 0
            return onConnection(event["up"]?.bool ?? false, resume: event["resume"])
        case "clear_memory": return [send("maximus.control", ["event": "clear_memory"])]
        case "settings":
            resumeAfter = Self.milliseconds(event["settings"], "resume_after_ms", resumeAfter)
            editWait = Self.milliseconds(event["settings"], "edit_wait_ms", editWait)
            requestWait = Self.milliseconds(event["settings"], "request_wait_ms", requestWait)
            requestIdle = Self.milliseconds(event["settings"], "request_idle_ms", requestIdle)
            return []
        case "tick": return onTick(now)
        default: return []
        }
    }

    // MARK: From the server

    private func isCurrent(_ message: JSONValue) -> Bool {
        guard online, let messageEpoch = message["epoch"]?.int else { return false }
        return messageEpoch == epoch
    }

    private func open() {
        isOpen = true
        silent = 0
        ask += 1
        isUnanswered = true
    }

    private func asked() -> CoreEffect {
        send("maximus.control", ["event": "asked", "ask": .number(Double(ask))])
    }

    private func waitForAnswer(_ now: UInt64) -> [CoreEffect] {
        answerDue = now + requestWait
        return [.wake(atMs: now + requestWait)]
    }

    /// Speech that was already under way at Stop does not open a request: only new speech does.
    private func onSpeech(_ state: String, _ now: UInt64) -> [CoreEffect] {
        var out: [CoreEffect] = []
        if state == "started" {
            open()
            out.append(asked())
        }
        speaking = state != "ended" && isOpen
        if state == "ended", isOpen, isUnanswered { out += waitForAnswer(now) }
        return out + closeIfFinished() + captureNeeded()
    }

    /// Only news about the newest request closes it.
    private func closeIfFinished() -> [CoreEffect] {
        guard isOpen, !speaking, let task, task.isFinished, task.ask == ask else { return [] }
        return close()
    }

    private func close() -> [CoreEffect] {
        isOpen = false
        isUnanswered = false
        answerDue = nil
        return [.releaseAll] + cancelJobs(status: "cancelled")
    }

    /// Whether the server is expected to say something now.
    private var isListening: Bool { isOpen && !isReviewing && !speaking && !paused }

    /// Asks to be woken when the server will have been silent for too long.
    private func watchSilence(_ now: UInt64) -> [CoreEffect] {
        if let wake = idleWake, wake <= now { idleWake = nil }
        let due = now + (requestIdle > silent ? requestIdle - silent : 1)
        guard isListening, idleWake.map({ $0 > due }) ?? true else { return [] }
        idleWake = due
        return [.wake(atMs: due)]
    }

    private func onTask(_ message: JSONValue?) -> [CoreEffect] {
        guard isOpen, let message, isCurrent(message), let id = message["task"]?.string, let rev = message["rev"]?.int,
            let state = message["state"]?.string
        else { return [] }
        if let task, task.id == id, rev < task.rev { return [] }
        let changed = task.map { $0.id != id || $0.rev != rev } ?? false
        let next = TaskState(id: id, rev: rev, state: state, title: message["title"]?.string ?? "", ask: message["ask"]?.int)
        task = next
        if next.ask == ask {
            isUnanswered = false
            answerDue = nil
        }
        let dropped = changed ? [.releaseAll] + cancelJobs(status: "stale") : next.isFinished ? cancelJobs(status: "cancelled") : []
        return dropped + closeIfFinished() + captureNeeded()
    }

    private func onAction(_ message: JSONValue?, _ now: UInt64) -> [CoreEffect] {
        guard let message, let action = try? Action(message) else {
            guard let id = message?["id"]?.string else { return [] }
            return [result(id, "refused")]
        }
        guard !seen.contains(action.id) else { return [] }
        guard online, isOpen, let task, !task.isFinished, action.epoch == epoch, action.task == task.id, action.rev == task.rev else {
            return [result(action.id, "stale")]
        }
        seen.insert(action.id)
        if action.kind == .clear { return [.clear(ids: action.ids), result(action.id, "done")] }
        if action.kind.isDrawing { return [.draw(action), result(action.id, "done")] }
        let ready = Rules.needsSettling(action) ? now + editWait : now
        jobs.append(Job(action: action, stage: .waiting(until: ready)))
        return ready > now ? [.wake(atMs: ready)] : []
    }

    /// One action at a time, in the order they came.
    private func startNext(_ now: UInt64) -> [CoreEffect] {
        guard !paused, online, let first = jobs.first, case .waiting(let until) = first.stage, now >= until else {
            return []
        }
        jobs[0].stage = .checking
        return look(0, now)
    }

    // MARK: From the app

    /// Only the answer to the latest look counts.
    private func onChecked(_ event: JSONValue, _ now: UInt64) -> [CoreEffect] {
        guard !paused, let id = event["id"]?.string, let check = event["check"]?.int,
            let index = jobs.firstIndex(where: { $0.action.id == id && $0.look == check })
        else { return [] }
        jobs[index].lookDue = .max
        let job = jobs[index]
        let verdict = Rules.judge(job.action, event)
        switch (job.stage, verdict) {
        case (.approving(let digest), .ask(let approval)):
            // Read again while the card was open. A changed message gets a new card.
            guard digest != approval.digest else { return [] }
            jobs[index].stage = .approving(digest: approval.digest)
            return [.approvalShow(approval)]
        case (.approving, _): return [.approvalHide(id: id)] + finish(index, "stale")
        case (.checking, .refuse), (.rechecking, .refuse): return finish(index, "refused")
        case (.checking, .missing), (.rechecking, .missing): return finish(index, "failed")
        case (.checking, .ask) where job.action.fromPartial && speaking:
            // Nothing consequential starts from an unfinished sentence.
            return finish(index, "refused")
        case (.checking, .ask(let approval)):
            jobs[index].stage = .approving(digest: approval.digest)
            return [.approvalShow(approval)]
        case (.rechecking(let digest), .ask(let approval)) where digest != approval.digest:
            // What it describes has changed since the person said yes, so it asks again.
            jobs[index].stage = .approving(digest: approval.digest)
            return [.approvalShow(approval)]
        case (.checking, .allow), (.rechecking, .ask), (.rechecking, .allow):
            jobs[index].stage = .performing
            return [.perform(id: id, Rules.judged(job.action, event))]
        default: return []
        }
    }

    private func onPerformed(_ event: JSONValue) -> [CoreEffect] {
        guard let id = event["id"]?.string,
            let index = jobs.firstIndex(where: { $0.action.id == id && $0.stage == .performing })
        else { return [] }
        return finish(index, event["ok"]?.bool == true ? "done" : event["partial"]?.bool == true ? "unknown" : "failed")
    }

    private func onApproval(_ event: JSONValue, _ now: UInt64) -> [CoreEffect] {
        guard let id = event["approval"]?.string, let digest = event["digest"]?.string,
            let index = jobs.firstIndex(where: { $0.action.id == id && $0.stage == .approving(digest: digest) })
        else { return [] }
        guard event["yes"]?.bool == true else { return [.approvalHide(id: id)] + finish(index, "denied") }
        jobs[index].stage = .rechecking(digest: digest)
        return [.approvalHide(id: id)] + look(index, now)
    }

    /// The person's hands always win. While an approval waits there is nothing to pause: they need the mouse to answer.
    private func onUserInput(_ now: UInt64) -> [CoreEffect] {
        lastInput = now
        guard !jobs.isEmpty || task?.state == "working", !isReviewing else { return [] }
        let wake = CoreEffect.wake(atMs: now + resumeAfter)
        guard !paused else { return [wake] }
        paused = true
        let interrupted = jobs.filter { $0.stage == .performing }.map { result($0.action.id, "unknown") }
        // Anything already checked is checked again afterwards, because the person may have changed the screen.
        jobs = jobs.filter { $0.stage != .performing }.map { Job(action: $0.action, stage: .waiting(until: now)) }
        return [.releaseAll] + interrupted + [send("maximus.control", ["event": "takeover"]), wake]
    }

    private func resume() -> [CoreEffect] {
        paused = false
        return [send("maximus.control", ["event": "resume"])]
    }

    private func onTick(_ now: UInt64) -> [CoreEffect] {
        let unanswered = answerDue.map { now >= $0 } ?? false && !speaking
        let isSilent = isListening && silent >= requestIdle
        let late = jobs.firstIndex { now >= $0.lookDue }
        return (paused && now >= lastInput + resumeAfter ? resume() : [])
            + (late.map { finish($0, "failed", reason: "target_not_read") } ?? [])
            + (unanswered || isSilent ? close() + captureNeeded() : [])
    }

    private func onConnection(_ up: Bool, resume: JSONValue?) -> [CoreEffect] {
        let changed = up != online
        online = up
        if up {
            let waiting = unreported.map(JSONValue.string)
            unreported = []
            let fields: [String: JSONValue?] = ["waiting": .array(waiting), "resume": resume]
            return [send("maximus.hello", fields.compactMapValues { $0 })] + captureNeeded()
        }
        guard changed else { return [] }
        let hide = hideApprovals()
        unreported += jobs.map(\.action.id)
        jobs = []
        capturing = false
        return [.releaseAll] + hide + [.capture(on: false)]
    }

    private func stop() -> [CoreEffect] {
        epoch += 1
        let dropped = hideApprovals()
        jobs = []
        task = nil
        paused = false
        speaking = false
        isOpen = false
        isUnanswered = false
        answerDue = nil
        capturing = false
        lastEscape = nil
        return [.releaseAll] + dropped + [.capture(on: false), send("maximus.control", ["event": "stop"])]
    }

    // MARK: Helpers

    private var isReviewing: Bool {
        jobs.contains { if case .approving = $0.stage { true } else { false } }
    }

    private func hideApprovals() -> [CoreEffect] {
        jobs.compactMap { if case .approving = $0.stage { .approvalHide(id: $0.action.id) } else { nil } }
    }

    private func cancelJobs(status: String) -> [CoreEffect] {
        let hidden = hideApprovals()
        // An action already running is left to finish, and its result is still reported.
        let dropped = jobs.filter { $0.stage != .performing }
        jobs = jobs.filter { $0.stage == .performing }
        return hidden + dropped.map { result($0.action.id, status) }
    }

    private func finish(_ index: Int, _ status: String, reason: String? = nil) -> [CoreEffect] {
        [result(jobs.remove(at: index).action.id, status, reason: reason)]
    }

    private func captureNeeded() -> [CoreEffect] {
        let needed = online && isOpen
        guard needed != capturing else { return [] }
        capturing = needed
        return [.capture(on: needed)]
    }

    private func look(_ index: Int, _ now: UInt64) -> [CoreEffect] {
        looks += 1
        jobs[index].look = looks
        jobs[index].lookDue = now + Self.lookLimit
        let action = jobs[index].action
        return [
            .checkTarget(
                TargetCheck(
                    id: action.id, display: action.display, point: action.point, end: nil, target: action.target,
                    check: looks, app: action.app)),
            .wake(atMs: now + Self.lookLimit),
        ]
    }

    private func result(_ id: String, _ status: String, reason: String? = nil) -> CoreEffect {
        let fields: [String: JSONValue?] = ["id": .string(id), "status": .string(status), "reason": reason.map(JSONValue.string)]
        return send("maximus.result", fields.compactMapValues { $0 })
    }

    private func send(_ track: String, _ fields: [String: JSONValue]) -> CoreEffect {
        .send(track: track, payload: .object(fields.merging(["v": 1, "epoch": .number(Double(epoch))]) { mine, _ in mine }))
    }

    private func barEffect() -> CoreEffect {
        if !online { return .bar(.offline, text: "") }
        if paused { return .bar(.paused, text: "") }
        if isReviewing { return .bar(.review, text: "") }
        if let task, ["working", "asking"].contains(task.state) || !jobs.isEmpty { return .bar(.working, text: task.title) }
        return speaking ? .bar(.listening, text: "") : .bar(.idle, text: "")
    }
}
