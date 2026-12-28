import Foundation
import MaximusKit
import Testing
import os

@testable import MaximusChild
@testable import MaximusHearing

/// With a made-up program that speaks the protocol of the real one. No microphone and no model.
@MainActor @Suite(.serialized) final class LocalHearingTests {
    nonisolated static let script = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appending(path: "made_up_nemo.py").path
    nonisolated static let fits: Helper.Look = { _ in .yes }
    private var words: [String] = []

    private func hearing(_ how: String = "good", isGenuine: Bool = true, timing: Helper.Timing = .init()) -> LocalHearing {
        let hearing = LocalHearing(
            command: { ["/usr/bin/python3", Self.script, String($0), how] }, compare: { isGenuine ? Self.fits : nil }, timing: timing,
            patience: how == "mute" ? .milliseconds(300) : .seconds(60))
        hearing.onWords = { [weak self] in self?.words.append($0.text) }
        hearing.open()
        return hearing
    }

    private func about(_ hearing: LocalHearing) async throws -> (pid: pid_t, environment: [String: String]) {
        let data = try await URLSession.shared.data(from: #require(hearing.door).url("http", "/health")).0
        let found = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
        return (try #require(found["pid"] as? Int32), try #require(found["env"] as? [String: String]))
    }

    private func isThere(_ pid: pid_t) -> Bool { kill(pid, 0) == 0 }

    private func final(_ hearing: LocalHearing) async -> HeardWords { await withCheckedContinuation { over in hearing.finish { over.resume(returning: $0) } } }

    private func sound(_ seconds: Double, _ level: Float = 0.5) -> [Float] { [Float](repeating: level, count: Int(seconds * 16_000)) }

    @Test func wordsComeWhileThePersonSpeaksAndThenTheWholeSentence() async {
        let hearing = hearing()
        defer { hearing.close() }
        #expect(!hearing.isReady)
        #expect(await until { hearing.isReady })
        hearing.start()
        hearing.hear(sound(0.5))
        #expect(await until { words == ["yes"] })
        hearing.hear(sound(0.5))
        #expect(await until { words == ["yes", "yes but"] })
        let whole = await final(hearing)
        #expect(whole.text == "Yes but. 16383" && !whole.isCut)
        let begins: [Double] = whole.words.prefix(2).map { word in (word.begin * 100).rounded() / 100 }
        // The sound begins with the sentence and never pauses: the first word began there, the second where the first ended.
        #expect(begins == [0, 0.3])
        // The next sentence knows nothing of this one, and a sentence without sound is empty.
        hearing.start()
        hearing.hear(sound(0.1, -2))
        #expect(await final(hearing).text == ". -32767")
        hearing.start()
        #expect(await final(hearing) == HeardWords(""))
    }

    /// The program asks every 30 seconds whether anybody is there. That is no end of a long sentence.
    @Test func aPingDoesNotCutTheSentence() async {
        let hearing = hearing("pings")
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        hearing.start()
        try? await Task.sleep(for: .milliseconds(300))
        hearing.hear(sound(1))
        #expect(await until { words.last == "yes but" })
        let whole = await final(hearing)
        #expect(whole.text == "Yes but. 16383" && !whole.isCut)
    }

    @Test func aStoppedSentenceSaysNothingMore() async {
        let hearing = hearing()
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        hearing.start()
        hearing.hear(sound(0.5))
        hearing.stop()
        try? await Task.sleep(for: .milliseconds(300))
        #expect(words.isEmpty)
        #expect(await final(hearing).isCut)
    }

    @Test(arguments: ["crashes", "mute"]) func aSentenceWithoutItsEndIsCut(how: String) async {
        let hearing = hearing(how)
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        hearing.start()
        hearing.hear(sound(0.5))
        #expect(await final(hearing).isCut)
    }

    /// "Yes", a pause, and then "but not that" must not be a yes, whether the first answer is there by then or not.
    @Test(arguments: [true, false]) func whoeverGoesOnAfterTheEndHasNotSaidAllOfIt(isAnswered: Bool) async {
        let hearing = hearing()
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        hearing.start()
        hearing.hear(sound(0.5))
        var first: HeardWords?
        hearing.finish { first = $0 }
        if isAnswered { #expect(await until { first?.isCut == false }) }
        hearing.hear(sound(0.5))
        #expect(await final(hearing).isCut)
        #expect(first?.isCut == !isAnswered)
    }

    /// The program says that it has everything, while most of the sound still waits here.
    @Test func anEndBeforeAllOfTheSoundIsOutIsCut() async {
        let hearing = hearing("early")
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        hearing.start()
        hearing.hear(sound(9.9))
        #expect(await final(hearing).isCut)
    }

    /// Both listen on the same port, as macOS allows for this program.
    @Test func anotherProgramOnTheSamePortGetsNoSoundAndIsNotBelieved() async throws {
        let mark = FileManager.default.temporaryDirectory.appending(path: "stolen-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: mark) }
        let hearing = hearing(timing: .init(pauses: [.milliseconds(100)]))
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        let port = try #require(hearing.door).port
        let environment = ["NEMO_SPEECH_HTTP_API_KEY": "", "PATH": "/usr/bin:/bin"]
        let thief = try #require(ChildProgram(["/usr/bin/python3", Self.script, String(port), "thief", mark.path], environment: environment))
        defer { thief.close() }
        #expect(await until { thief.listener(on: port) != nil })
        hearing.start()
        hearing.hear(sound(0.5))
        #expect(await final(hearing).isCut)
        #expect(words.isEmpty && !FileManager.default.fileExists(atPath: mark.path))
        // It goes on elsewhere.
        #expect(await until { hearing.isReady && hearing.door?.port != port })
        hearing.start()
        hearing.hear(sound(0.5))
        #expect(await final(hearing).text == "Yes. 16383")
    }

    @Test func oneThatNeverAnswersIsStartedLaterEachTime() async throws {
        let starts = OSAllocatedUnfairLock(initialState: 0)
        let timing = Helper.Timing(start: .milliseconds(200), lived: .milliseconds(50), pauses: [.milliseconds(50), .seconds(60)])
        let command: @Sendable (UInt16) -> [String] = { _ in
            starts.withLock { $0 += 1 }
            return ["/bin/sleep", "30"]
        }
        let hearing = LocalHearing(command: command, compare: { Self.fits }, timing: timing)
        defer { hearing.close() }
        hearing.open()
        #expect(await until { starts.withLock { $0 } == 2 })
        try await Task.sleep(for: .seconds(2))
        #expect(starts.withLock { $0 } == 2)
    }

    @Test func itGetsAKeyAndNothingElseOfOurs() async throws {
        setenv("MAXIMUS_MADE_UP_SECRET", "x", 1)
        let hearing = hearing()
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        let environment = try await about(hearing).environment
        #expect(environment["NEMO_SPEECH_HTTP_API_KEY"] == hearing.door?.key && (hearing.door?.key.count ?? 0) > 30)
        #expect(environment["MAXIMUS_MADE_UP_SECRET"] == nil)
    }

    @Test func itEndsWhenItIsClosed() async throws {
        let hearing = hearing()
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        let pid = try await about(hearing).pid
        hearing.close()
        #expect(!hearing.isReady)
        #expect(await until { !isThere(pid) })
    }

    @Test func itIsStartedAgain() async throws {
        let hearing = hearing(timing: .init(pauses: [.milliseconds(100)]))
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        let (door, pid) = (hearing.door, try await about(hearing).pid)
        kill(pid, SIGKILL)
        #expect(await until { hearing.isReady && hearing.door != door })
        #expect(try await about(hearing).pid != pid)
    }

    /// It still listens, but gives no answer. The app stops waiting before the recogniser counts as stuck.
    @Test(arguments: [true, false]) func oneThatLeavesTwoSentencesWithoutAnAnswerIsStartedAgain(isGivenUp: Bool) async throws {
        let hearing = hearing("mute")
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        let door = hearing.door
        let pid = try await about(hearing).pid
        for _ in 0..<2 {
            hearing.start()
            hearing.hear(sound(0.5))
            if isGivenUp {
                hearing.finish { _ in Issue.record("nobody waits for this any more") }
                hearing.stop()
            } else {
                #expect(await final(hearing).isCut)
            }
        }
        #expect(await until { hearing.isReady && hearing.door != door })
        #expect(await until { !isThere(pid) })
    }

    /// One bad sentence can be chance. This one is stuck as soon as it gets more sound than may wait.
    @Test func anAnswerInBetweenShowsThatItDoesNotHang() async {
        let hearing = hearing()
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        let door = hearing.door
        func isStuck() {
            hearing.start()
            hearing.hear(sound(10.1))
        }
        isStuck()
        hearing.start()
        hearing.hear(sound(0.5))
        #expect(await final(hearing).text == "Yes. 16383")
        isStuck()
        #expect(hearing.door == door)
        isStuck()
        #expect(!hearing.isReady)
        #expect(await until { hearing.isReady && hearing.door != door })
    }

    @Test func filesThatSomebodyChangedAreNotStarted() async {
        let hearing = hearing(isGenuine: false)
        defer { hearing.close() }
        var isTold = false
        hearing.onNotGenuine = { isTold = true }
        #expect(await until { isTold })
        try? await Task.sleep(for: .seconds(1))
        #expect(!hearing.isReady)
    }

    /// A disk that is busy or away for a moment says nothing about the files, so it looks once more and then says only that.
    @Test(arguments: [1, 9]) func filesThatCannotBeReadAreNotCalledChanged(failures: Int) async {
        let left = OSAllocatedUnfairLock(initialState: failures)
        let hearing = LocalHearing(
            command: { ["/usr/bin/python3", Self.script, String($0), "good"] },
            compare: {
                let fails = left.withLock { left in
                    left -= 1
                    return left >= 0
                }
                if fails { throw CocoaError(.fileReadUnknown) }
                return Self.fits
            }, timing: .init(again: .milliseconds(50)))
        defer { hearing.close() }
        var isTold = false
        hearing.onNotGenuine = { Issue.record("nobody knows that") }
        hearing.onUnreadable = { isTold = true }
        hearing.open()
        #expect(await until { hearing.isReady || isTold })
        #expect(isTold == (failures > 1) && hearing.isReady != isTold)
        #expect(left.withLock { $0 } == (failures > 1 ? 7 : -1))
    }

    /// That says nothing about the files that are there now, so the person is not asked to load them again.
    @Test func oneThatRunsWithOtherFilesIsEndedAndStartedAgain() async {
        let looks = Looks([.no, .notYet, .notYet, .yes])
        let look: Helper.Look = { pid in looks.next(pid) }
        let hearing = LocalHearing(
            command: { ["/usr/bin/python3", Self.script, String($0), "good"] }, compare: { look }, timing: .init(pauses: [.milliseconds(50)]))
        defer { hearing.close() }
        hearing.onNotGenuine = { Issue.record("the files are fine") }
        hearing.open()
        #expect(await until { hearing.isReady })
        #expect(looks.left == 0 && looks.programs == 2)
    }

    private func running(_ program: String, in child: ChildProgram) -> pid_t? {
        var (group, path) = ([pid_t](repeating: 0, count: 64), [CChar](repeating: 0, count: 4096))
        proc_listpgrppids(child.pid, &group, Int32(MemoryLayout<pid_t>.stride * group.count))
        return group.first { pid in
            guard pid > 0, proc_pidpath(pid, &path, UInt32(path.count)) > 0 else { return false }
            return [program, "/private" + program].contains(String(cString: path))  // temporary files have both names
        }
    }

    /// `/bin/sleep` belongs to root, and the made ones to us.
    @Test func aProgramIsKnownByTheFilesThatItHasLoaded() async throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: "known-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let (one, other) = (folder.appending(path: "one"), folder.appending(path: "other"))
        let code = folder.appending(path: "wait.c")
        try Data("#include <unistd.h>\nint main(void) { sleep(30); return 0; }\n".utf8).write(to: code)
        for program in [one, other] {
            try #require(try Tool.succeeds("/usr/bin/cc", ["-o", program.path, code.path], within: .seconds(60)))
        }
        func answer(_ program: String, _ known: KnownFiles) async throws -> KnownFiles.Answer {
            let child = try #require(ChildProgram([program, "30"], environment: [:]))
            defer { child.close() }
            #expect(await until { running(program, in: child) != nil })
            return known.areAll(of: try #require(running(program, in: child)))
        }
        let known = KnownFiles([one], needed: [one])
        #expect(try await answer(one.path, known) == .yes)
        #expect(try await answer(other.path, known) == .no)
        #expect(try await answer("/bin/sleep", known) == .notYet)
        // Touched, though its bytes are the same. (macOS does not start a signed program whose bytes were written again in place.)
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: one.path)
        #expect(try await answer(one.path, known) == .no)
        #expect(KnownFiles([folder.appending(path: "none")], needed: []).areAll(of: getpid()) == .no)
    }

    @Test func aProgramThatNeverAnswersIsLetGo() async throws {
        let log = FileManager.default.temporaryDirectory.appending(path: "silent-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: log) }
        let timing = Helper.Timing(start: .milliseconds(300), pauses: [.milliseconds(50)])
        let hearing = LocalHearing(
            command: { _ in ["/bin/sh", "-c", "echo $$ >> '\(log.path)'; exec /bin/sleep 987"] }, compare: { Self.fits }, timing: timing)
        defer { hearing.close() }
        hearing.open()
        func first() -> pid_t? { (try? String(contentsOf: log, encoding: .utf8))?.split(separator: "\n").first.flatMap { pid_t($0) } }
        #expect(await until { first() != nil })
        let pid = try #require(first())
        #expect(await until { !isThere(pid) })
        #expect(!hearing.isReady)
    }

    @Test func anotherProgramOnThePortIsNotIt() async throws {
        let child = try #require(ChildProgram(["/bin/sleep", "30"], environment: [:]))
        defer { child.close() }
        let hearing = hearing()
        defer { hearing.close() }
        #expect(await until { hearing.isReady })
        #expect(child.listener(on: try #require(hearing.door).port) == nil)
    }

    /// Only with the real program and model on this Mac: MAXIMUS_HEAR names a sound file of 16 kHz.
    @Test(.enabled(if: ProcessInfo.processInfo.environment["MAXIMUS_HEAR"] != nil)) func theRealOne() async throws {
        let file = try Data(contentsOf: URL(filePath: #require(ProcessInfo.processInfo.environment["MAXIMUS_HEAR"])))
        let samples = file.dropFirst(44).withUnsafeBytes { bytes in (0..<bytes.count / 2).map { Float(bytes.loadUnaligned(fromByteOffset: $0 * 2, as: Int16.self)) / 32_768 } }
        let hearing = LocalHearing()
        hearing.note = { print($0) }
        defer { hearing.close() }
        let began = ContinuousClock.now
        hearing.open()
        #expect(await until { hearing.isReady })
        print("ready after", began.duration(to: .now))
        for _ in 0..<3 {
            let start = ContinuousClock.now
            hearing.onWords = { print(start.duration(to: .now), $0.text, $0.words.last?.begin ?? -1) }
            hearing.start()
            for n in stride(from: 0, to: samples.count, by: 320) {
                try await Task.sleep(until: start + .milliseconds(n / 16), clock: .continuous)
                hearing.hear(Array(samples[n..<min(n + 320, samples.count)]))
            }
            let end = ContinuousClock.now
            print("final", await final(hearing).text, end.duration(to: .now))
        }
    }
}

/// Gives these answers one after the other.
private final class Looks: Sendable {
    private let state: OSAllocatedUnfairLock<(answers: [KnownFiles.Answer], pids: Set<pid_t>)>
    init(_ answers: [KnownFiles.Answer]) { state = OSAllocatedUnfairLock(initialState: (answers, [])) }
    func next(_ pid: pid_t) -> KnownFiles.Answer {
        state.withLock {
            $0.pids.insert(pid)
            return $0.answers.isEmpty ? .no : $0.answers.removeFirst()
        }
    }
    var left: Int { state.withLock { $0.answers.count } }
    var programs: Int { state.withLock { $0.pids.count } }
}
