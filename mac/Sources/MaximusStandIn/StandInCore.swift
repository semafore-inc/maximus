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
    }

    private struct TaskState {
        let id: String
        let rev: Int
        let state: String
        let title: String
    }

    private var epoch = 0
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
    private var online = true
    private var capturing = false
    private var lastEscape: UInt64?
    private var lastBar: CoreEffect?
    private var resumeAfter: UInt64
    private var editWait: UInt64

    public init(settings: JSONValue = [:]) {
        resumeAfter = Self.milliseconds(settings, "resume_after_ms", 1500)
        editWait = Self.milliseconds(settings, "edit_wait_ms", 400)
    }

    private static func milliseconds(_ json: JSONValue?, _ key: String, _ fallback: UInt64) -> UInt64 {
        json?[key]?.number.flatMap { $0 >= 0 ? UInt64($0) : nil } ?? fallback
    }

    public func handle(_ eventJSON: String, nowMs now: UInt64) -> String {
        guard let event = try? JSONValue(parsing: eventJSON), let name = event["event"]?.string else { return "[]" }
        var out = effects(name, event, now)
        out += startNext(now)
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
            guard let message = event["message"], isCurrent(message), let text = message["text"]?.string else { return [] }
            return [.say(text)]
        case "target_checked": return onChecked(event)
        case "performed": return onPerformed(event)
        case "user_input": return onUserInput(now)
        case "speech":
            return onSpeech(event["state"]?.string ?? "ended")
        case "typed":
            guard online, let text = event["text"]?.string else { return [] }
            let on = capturing ? [] : [CoreEffect.capture(on: true)]
            capturing = true
            isOpen = true
            if let last = task, ["done", "failed"].contains(last.state) { task = nil }
            return [send("maximus.typed", ["text": .string(text)])] + on
        case "stop": return stop()
        case "escape":
            defer { lastEscape = now }
            guard let last = lastEscape, now - last <= 1000 else { return [] }
            return stop()
        case "resume":
            isOpen = true
            return paused ? resume() : []
        case "approval": return onApproval(event)
        case "connection": return onConnection(event["up"]?.bool ?? false, resume: event["resume"])
        case "clear_memory": return [send("maximus.control", ["event": "clear_memory"])]
        case "settings":
            resumeAfter = Self.milliseconds(event["settings"], "resume_after_ms", resumeAfter)
            editWait = Self.milliseconds(event["settings"], "edit_wait_ms", editWait)
            return []
        case "tick": return onTick(now)
        default: return []
        }
    }

    // MARK: From the server

    private func isCurrent(_ message: JSONValue) -> Bool {
        guard online, let messageEpoch = message["epoch"]?.int else { return false }
        return messageEpoch >= epoch
    }

    /// Speech that was already under way at Stop does not open a request: only new speech does.
    private func onSpeech(_ state: String) -> [CoreEffect] {
        if state == "started" {
            isOpen = true
            // A new request. The end of the last one says nothing about it.
            if let last = task, ["done", "failed"].contains(last.state) { task = nil }
        }
        speaking = state != "ended" && isOpen
        closeIfFinished()
        return captureNeeded()
    }

    private func closeIfFinished() {
        if let task, ["done", "failed"].contains(task.state), !speaking { isOpen = false }
    }

    private func onTask(_ message: JSONValue?) -> [CoreEffect] {
        guard isOpen, let message, isCurrent(message), let id = message["task"]?.string, let rev = message["rev"]?.int,
            let state = message["state"]?.string
        else { return [] }
        if let task, task.id == id, rev < task.rev { return [] }
        epoch = message["epoch"]?.int ?? epoch
        let changed = task.map { $0.id != id || $0.rev != rev } ?? false
        task = TaskState(id: id, rev: rev, state: state, title: message["title"]?.string ?? "")
        closeIfFinished()
        return (changed ? cancelJobs(status: "stale") : []) + captureNeeded()
    }

    private func onAction(_ message: JSONValue?, _ now: UInt64) -> [CoreEffect] {
        guard let message, let action = try? Action(message) else {
            guard let id = message?["id"]?.string else { return [] }
            return [result(id, "refused")]
        }
        guard !seen.contains(action.id) else { return [] }
        guard online, isOpen, let task, action.epoch == epoch, action.task == task.id, action.rev == task.rev else {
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
        return [check(first.action)]
    }

    // MARK: From the app

    private func onChecked(_ event: JSONValue) -> [CoreEffect] {
        guard let id = event["id"]?.string, let index = jobs.firstIndex(where: { $0.action.id == id }), !paused else {
            return []
        }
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
            return [.perform(id: id, job.action)]
        default: return []
        }
    }

    private func onPerformed(_ event: JSONValue) -> [CoreEffect] {
        guard let id = event["id"]?.string,
            let index = jobs.firstIndex(where: { $0.action.id == id && $0.stage == .performing })
        else { return [] }
        return finish(index, event["ok"]?.bool == true ? "done" : event["partial"]?.bool == true ? "unknown" : "failed")
    }

    private func onApproval(_ event: JSONValue) -> [CoreEffect] {
        guard let id = event["approval"]?.string, let digest = event["digest"]?.string,
            let index = jobs.firstIndex(where: { $0.action.id == id && $0.stage == .approving(digest: digest) })
        else { return [] }
        guard event["yes"]?.bool == true else { return [.approvalHide(id: id)] + finish(index, "denied") }
        jobs[index].stage = .rechecking(digest: digest)
        return [.approvalHide(id: id), check(jobs[index].action)]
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
        paused && now >= lastInput + resumeAfter ? resume() : []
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

    private func finish(_ index: Int, _ status: String) -> [CoreEffect] {
        [result(jobs.remove(at: index).action.id, status)]
    }

    private func captureNeeded() -> [CoreEffect] {
        let needed = online && (speaking || ["listening", "working", "asking"].contains(task?.state ?? ""))
        guard needed != capturing else { return [] }
        capturing = needed
        return [.capture(on: needed)]
    }

    private func check(_ action: Action) -> CoreEffect {
        .checkTarget(TargetCheck(id: action.id, display: action.display, point: action.point, target: action.target))
    }

    private func result(_ id: String, _ status: String) -> CoreEffect {
        send("maximus.result", ["id": .string(id), "status": .string(status)])
    }

    private func send(_ track: String, _ fields: [String: JSONValue]) -> CoreEffect {
        .send(track: track, payload: .object(fields.merging(["v": 1, "epoch": .number(Double(epoch))]) { mine, _ in mine }))
    }

    private func barEffect() -> CoreEffect {
        if !online { return .bar(.offline, text: "") }
        if paused { return .bar(.paused, text: "") }
        if isReviewing { return .bar(.review, text: "") }
        if let task, task.state == "working" || !jobs.isEmpty { return .bar(.working, text: task.title) }
        return speaking ? .bar(.listening, text: "") : .bar(.idle, text: "")
    }
}
