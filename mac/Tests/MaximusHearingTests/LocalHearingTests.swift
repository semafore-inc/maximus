import Foundation
import MaximusKit
import Testing
import os

@testable import MaximusHearing

/// With a made-up program that speaks the protocol of the real one. No microphone and no model.
@MainActor @Suite(.serialized) final class LocalHearingTests {
    nonisolated static let script = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appending(path: "made_up_nemo.py").path
    nonisolated static let fits: Helper.Look = { _ in .yes }
    private var words: [String] = []

    private func hearing(_ how: String = "good", isGenuine: Bool = true, timing: Helper.Timing = .init()) -> LocalHearing {
        let hearing = LocalHearing(command: { ["/usr/bin/python3", Self.script, String($0), how] }, compare: { isGenuine ? Self.fits : nil }, timing: timing)
        hearing.onWords = { [weak self] in self?.words.append($0.text) }
        hearing.open()
        return hearing
    }

    private func until(_ seconds: Double = 20, _ wanted: () async -> Bool) async -> Bool {
        let latest = ContinuousClock.now + .seconds(seconds)
        while ContinuousClock.now < latest {
            if await wanted() { return true }
            try? await Task.sleep(for: .milliseconds(20))
        }
        return false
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
        #expect(begins == [0.05, 0.55])
        // The next sentence knows nothing of this one, and a sentence without sound is empty.
        hearing.start()
        hearing.hear(sound(0.1, -2))
        #expect(await final(hearing).text == ". -32767")
        hearing.start()
        #expect(await final(hearing) == HeardWords(""))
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
        let log = FileManager.default.temporaryDirectory.appending(path: "starts-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: log) }
        let timing = Helper.Timing(start: .milliseconds(200), lived: .milliseconds(50), pauses: [.milliseconds(50), .seconds(60)])
        let hearing = LocalHearing(command: { _ in ["/bin/sh", "-c", "echo x >> '\(log.path)'; sleep 30"] }, compare: { Self.fits }, timing: timing)
        defer { hearing.close() }
        hearing.open()
        func starts() -> Int { ((try? String(contentsOf: log, encoding: .utf8)) ?? "").count / 2 }
        #expect(await until { starts() == 2 })
        #expect(await until(2) { starts() > 2 } == false)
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
        let pid = try await about(hearing).pid
        kill(pid, SIGKILL)
        #expect(await until { !hearing.isReady })
        #expect(await until { hearing.isReady })
        #expect(try await about(hearing).pid != pid)
    }

    @Test func filesThatSomebodyChangedAreNotStarted() async {
        let hearing = hearing(isGenuine: false)
        defer { hearing.close() }
        var isTold = false
        hearing.onNotGenuine = { isTold = true }
        #expect(await until { isTold })
        #expect(await until(1) { hearing.isReady } == false)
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

    @Test func aProgramThatNeverAnswersIsLetGo() async {
        let marker = "987.\(Int.random(in: 1000...9999))"
        let hearing = LocalHearing(command: { _ in ["/bin/sleep", marker] }, compare: { Self.fits }, timing: .init(start: .milliseconds(300), pauses: [.seconds(60)]))
        defer { hearing.close() }
        hearing.open()
        #expect(await until { isRunning(marker) })
        #expect(await until { !isRunning(marker) })
        #expect(!hearing.isReady)
    }

    private func isRunning(_ words: String) -> Bool {
        (try? Tool.succeeds("/usr/bin/pgrep", ["-qf", "^/bin/sleep \(words)"], within: .seconds(5))) == true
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
        defer { hearing.close() }
        let began = ContinuousClock.now
        hearing.open()
        #expect(await until(60) { hearing.isReady })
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
