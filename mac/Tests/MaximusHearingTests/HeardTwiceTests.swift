import Foundation
import MaximusKit
import Testing

@testable import MaximusChild
@testable import MaximusHearing

/// A finished sentence is heard once more as a whole, with a made-up program. The first text of its first second of sound is always
/// "Yes but. 16383".
@MainActor @Suite(.serialized) final class HeardTwiceTests {
    private var live: [String] = [], notes: [String] = []
    private let asked = FileManager.default.temporaryDirectory.appending(path: "asked-\(UUID().uuidString)")
    private var hearing: LocalHearing!

    deinit { try? FileManager.default.removeItem(at: asked) }

    private func open(_ again: String, how: String = "good", limits: HeardTwice.Limits = .init(patience: .seconds(20), both: .seconds(20))) async {
        let words = ["/usr/bin/python3", LocalHearingTests.script, "PORT", "\(how)=\(again)", asked.path]
        hearing = LocalHearing(command: { port in words.map { $0 == "PORT" ? String(port) : $0 } }, compare: { LocalHearingTests.fits }, hearsTwice: true, limits: limits)
        hearing.onWords = { [weak self] in self?.live.append($0.text) }
        hearing.note = { [weak self] in self?.notes.append($0) }
        hearing.open()
        #expect(await until { hearing.isReady })
    }

    /// The last text of so many seconds of sound.
    private func final(_ seconds: Double = 1) async -> HeardWords {
        hearing.start()
        hearing.hear([Float](repeating: 0.5, count: Int(seconds * 16_000)))
        return await withCheckedContinuation { over in hearing.finish { over.resume(returning: $0) } }
    }

    private var requests: Int { (try? Data(contentsOf: asked)).map { String(decoding: $0, as: UTF8.self).components(separatedBy: "RIFF").count - 1 } ?? 0 }

    @Test(arguments: ["Yes, but 16383.", "In pieces: yes but 16,383"]) func theSecondTextCountsAndTheLiveWordsStay(text: String) async {
        await open(text)
        defer { hearing.close() }
        let last = await final()
        #expect(last.text == text && last.first == "Yes but. 16383" && !last.isCut)
        #expect(live == ["yes", "yes but", "Yes but. 16383"], "they show while the person speaks, as before")
        #expect(notes.count == 1 && notes[0].hasPrefix("the speech was heard twice, which took "))
    }

    @Test func theWordsKeepTheirTimes() async {
        await open("Yes, but only 16383.")
        defer { hearing.close() }
        let last = await final()
        #expect(last.words.map(\.text) == ["Yes,", "but", "only", "16383."])
        #expect(last.words.map(\.begin) == last.words.map(\.begin).sorted() && last.words.first?.begin == 0)
    }

    @Test func allOfTheSoundGoesThereAsASoundFile() async throws {
        await open("Yes, but 16383.")
        defer { hearing.close() }
        _ = await final()
        let request = try Data(contentsOf: asked)
        let start = try #require(request.range(of: Data("RIFF".utf8))).lowerBound
        let size = 32_000
        #expect(request[(start + 8)..<(start + 16)] == Data("WAVEfmt ".utf8))
        #expect(request[(start + 44)..<(start + 44 + size)] == Sentence.bytes(of: [Float](repeating: 0.5, count: size / 2)))
        #expect(request[(start + 44 + size)...].starts(with: Data("\r\n--maximus-".utf8)), "and nothing after it")
        #expect(String(decoding: request[..<start], as: UTF8.self).contains("name=\"response_format\"\r\n\r\njson\r\n"))
    }

    @Test(arguments: [
        ("refuses", "it refused, with status 503"), ("no text", "it sent something that is no text"), ("far too much", "it sent far too much"),
        ("crashes", "it could not be reached"), ("", "it heard nothing"),
    ]) func theFirstTextCountsIfTheSecondTimeFails(again: String, why: String) async {
        await open(again)
        defer { hearing.close() }
        let last = await final()
        #expect(last.text == "Yes but. 16383" && last.first == nil && !last.isCut)
        #expect(notes.count == 1 && notes[0].hasPrefix("the first text of the speech was kept, after ") && notes[0].hasSuffix(": " + why))
    }

    @Test func nobodyWaitsForALateOne() async {
        await open("late", limits: .init(patience: .milliseconds(200)))
        defer { hearing.close() }
        let began = ContinuousClock.now
        let last = await final()
        #expect(last.text == "Yes but. 16383" && last.first == nil)
        #expect(began.duration(to: .now) < .milliseconds(1800))
        #expect(notes.count == 1 && notes[0].hasSuffix(": it took longer than 200 ms"))
        #expect(hearing.isReady, "the live words need the same program, so it is not started anew")
    }

    /// Both listen on the same port, as macOS allows for this program. The other one gets the second connection.
    @Test func anotherProgramOnTheSamePortGetsNoSound() async throws {
        await open("Yes, but 16383.")
        defer { hearing.close() }
        let door = try #require(hearing.door)
        let mark = FileManager.default.temporaryDirectory.appending(path: "stolen-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: mark) }
        hearing.start()
        hearing.hear([Float](repeating: 0.5, count: 16_000))
        #expect(await until { live.last == "yes but" })
        let words = ["/usr/bin/python3", LocalHearingTests.script, String(door.port), "again=Stolen.", mark.path]
        let thief = try #require(ChildProgram(words, environment: ["NEMO_SPEECH_HTTP_API_KEY": door.key, "PATH": "/usr/bin:/bin"]))
        defer { thief.close() }
        #expect(await until { thief.listener(on: door.port) != nil })
        let last = await withCheckedContinuation { over in hearing.finish { over.resume(returning: $0) } }
        #expect(last.text == "Yes but. 16383" && last.first == nil)
        #expect(notes.map { $0.hasSuffix(": another program answers in its place") } == [true])
        #expect(!FileManager.default.fileExists(atPath: mark.path) && hearing.door != door)
    }

    @Test func aRefusalIsNeverLost() async {
        await open("Yes, that 16383.")
        defer { hearing.close() }
        // Two seconds are "Yes but not that".
        let last = await final(2)
        #expect(last.text == "Yes but not that. 16383" && !last.isCut)
        #expect(notes.count == 1 && notes[0].hasSuffix(": it lost a word that stops or limits"))
    }

    @Test func thePersonIsAskedIfBothRefuseSomethingElse() async {
        await open("Not yes, but that 16383.")
        defer { hearing.close() }
        #expect(await final(2) == HeardWords("", isCut: true, isUnclear: true))
        #expect(notes.count == 1 && notes[0].hasPrefix("the person is asked to say it again, after "))
    }

    /// A model that must write something invents it.
    @Test func whatHadNoWordIsNotHeardAgain() async {
        await open("Thank you.", how: "deaf")
        defer { hearing.close() }
        let last = await final()
        #expect(last.text.isEmpty && !last.isCut)
        #expect(notes.isEmpty && requests == 0)
    }

    @Test func aSentenceThatIsTooLongIsHeardOnce() async {
        await open("Yes, but 16383.", limits: .init(most: 16_000))
        defer { hearing.close() }
        #expect(await final().first == nil)
        #expect(notes.map { $0.hasSuffix(": the speech was too long to be heard twice") } == [true] && requests == 0)
    }

    /// "Yes", a pause, and then "but not that", while the second text is still on its way.
    @Test func whoeverGoesOnMeanwhileHasNotSaidAllOfIt() async {
        await open("late")
        defer { hearing.close() }
        hearing.start()
        hearing.hear([Float](repeating: 0.5, count: 16_000))
        var first: HeardWords?
        hearing.finish { first = $0 }
        #expect(await until { requests == 1 })
        try? await Task.sleep(for: .milliseconds(300))
        let last = await withCheckedContinuation { over in hearing.finish { over.resume(returning: $0) } }
        #expect(first?.isCut == true && last.isCut)
        #expect(notes.isEmpty)
    }

    /// A "stop" may come right after the sentence, and it waits in line behind it.
    @Test(arguments: [false, true]) func theFirstTextCountsAtOnceIfThePersonGoesOn(isEarly: Bool) async {
        await open("late")
        defer { hearing.close() }
        hearing.start()
        hearing.hear([Float](repeating: 0.5, count: 16_000))
        var last: HeardWords?
        hearing.finish { last = $0 }
        if !isEarly {
            #expect(await until { requests == 1 })
            try? await Task.sleep(for: .milliseconds(300))
            #expect(last == nil)
        }
        hearing.hurry()
        #expect(isEarly || last != nil, "without another moment")
        #expect(await until { last != nil })
        #expect(last?.text == "Yes but. 16383" && last?.first == nil && last?.isCut == false)
        #expect(notes.count == 1 && notes[0].hasSuffix(": the person went on speaking"))
    }

    @Test func nothingComesAfterItWasStopped() async {
        await open("late", limits: .init(patience: .milliseconds(500)))
        defer { hearing.close() }
        hearing.start()
        hearing.hear([Float](repeating: 0.5, count: 16_000))
        hearing.finish { _ in Issue.record("nobody waits for this any more") }
        #expect(await until { requests == 1 })
        hearing.stop()
        try? await Task.sleep(for: .milliseconds(800))
        #expect(notes.isEmpty)
    }

    @Test(arguments: [
        ("HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nhi", false, "hi"), ("HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nhi", true, nil),
        ("HTTP/1.0 200 OK\r\n\r\nhi", true, "hi"), ("HTTP/1.0 200 OK\r\n\r\nhi", false, nil), ("nonsense\r\n\r\n", true, nil), ("", true, nil),
        ("HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n1\r\nh\r\n1;x\r\ni\r\n0\r\n\r\n", false, "hi"),
        ("HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n1\r\nh\r\n", true, nil),
        ("HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n-1\r\nh\r\n", true, nil),
    ] as [(String, Bool, String?)]) func anAnswerIsWholeOrNothing(text: String, isOver: Bool, body: String?) {
        var answer = HTTPAnswer()
        let isLittle = answer.take(Data(text.utf8))
        #expect(isLittle)
        #expect(answer.whole(isOver: isOver).map { String(decoding: $0.body, as: UTF8.self) } == body)
    }
}
