import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import Testing

@testable import MaximusSemafore
@testable import SemaforeClient

/// What a server sends is read, measured and cut to size before the main thread sees any of it. Needs no server.
struct IntakeTests {
    typealias Theirs = SemaforeClient.JSONValue

    private func app(_ topic: String, _ data: Theirs) -> AgentEvent {
        .appEvent(AppEvent(topic: topic, data: data, contextVersion: 1, generation: nil))
    }

    @Test func aMessageIsReadAsItIs() {
        let data: Theirs = ["v": 1, "epoch": 3, "x": 0.5, "on": true, "text": "a", "none": nil, "keys": ["cmd", "s"], "target": ["label": "Bar"]]
        let wanted: MaximusKit.JSONValue = [
            "v": 1, "epoch": 3, "x": 0.5, "on": true, "text": "a", "none": .null, "keys": ["cmd", "s"], "target": ["label": "Bar"],
        ]
        #expect(Intake.read(app("maximus.action", data)) == .event(.message(topic: "maximus.action", wanted)))
    }

    /// The contract allows 20,000 characters to type. A server may write each as an escape, and an emoji needs two of those.
    @Test @MainActor func theLongestTextFitsAlsoWhenItIsEscaped() throws {
        let text = String(repeating: "\\ud83d\\ude00", count: 20_000), label = String(repeating: "\\ud83d\\ude00", count: 500)
        let frame = """
            {"type": "app.event", "server_seq": 1, "session_id": "\(UUID().uuidString)", "payload": {"topic": "maximus.action", "context_version": 1,
             "data": {"v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": "a", "frame": 1, "display": 1, "kind": "type",
             "text": "\(text)", "target": {"label": "\(label)", "role": "text area"}}}}
            """
        #expect(frame.utf8.count <= Intake.messageBytes)
        #expect(SemaforeWire.options(.platform).receiveQueue.messageBytes == Intake.messageBytes)
        guard case .event(let event) = try ServerFrame(parsing: Data(frame.utf8)).body,
            case .event(.message(_, let message)) = Intake.read(event)
        else { return #expect(Bool(false), "it was not read") }
        #expect(message["text"]?.string?.count == 20_000)
    }

    /// It is small to send, but takes the core and the app long to go through.
    @Test func aMessageOfVeryManyPiecesIsLeftOut() {
        let many = Theirs.array(Array(repeating: .object([:]), count: 80_000))
        let start = ContinuousClock.now
        #expect(Intake.read(app("maximus.action", ["id": "a", "junk": many])) == .unreadable)
        #expect(ContinuousClock.now - start < .milliseconds(20), "it is not even gone through")
        #expect(Intake.read(app("maximus.action", ["ids": .array(Array(repeating: "a", count: 256))])) != .unreadable)
    }

    @Test func whatTheAppHasNoUseForNeverReachesIt() {
        #expect(Intake.read(app("maximus.later", ["v": 1])) == .nothing)
        #expect(Intake.read(.other(type: "new", payload: .null)) == .nothing)
        #expect(Intake.read(.reconnecting) == .nothing)
    }

    @Test func theAppHearsWhenItsPicturesAreOfNoUse() {
        #expect(Intake.read(.videoRefresh(VideoRefresh(trackID: "screen"))) == .event(.needsWhole))
        #expect(Intake.read(.videoRefresh(VideoRefresh(trackID: "camera"))) == .nothing)
    }

    /// "Do not s..." must not count as a whole sentence.
    @Test(arguments: [("final", nil, false), ("incomplete", "fell_behind", true)] as [(String, String?, Bool)])
    func theAppHearsHowASentenceEnded(_ state: String, _ reason: String?, _ isCut: Bool) {
        func words(_ state: String, _ reason: String?, on track: String = "mic") -> AgentEvent {
            .inputTranscript(InputTranscript(
                trackID: track, utterance: 7, revision: 3, state: state, reason: reason, settled: "do not", pending: "", words: [],
                startMicroseconds: 0, endMicroseconds: 90))
        }
        #expect(Intake.read(words(state, reason)) == .event(.sentenceOver(7, isCut: isCut)))
        #expect(Intake.read(words(state, reason, on: "other")) == .nothing)
        #expect(Intake.read(words("live", nil)) == .event(.speech(.partial, text: "do not", sentence: 7)))
    }

    @Test func aVeryLongTranscriptKeepsItsEnd() {
        let words = InputTranscript(
            trackID: "mic", utterance: 1, revision: 1, state: "live", reason: nil, settled: String(repeating: "a", count: 200_000),
            pending: "the end", words: [], startMicroseconds: 0, endMicroseconds: nil)
        guard case .event(.speech(.partial, let text, _)) = Intake.read(.inputTranscript(words)) else { return #expect(Bool(false)) }
        #expect(text.count == Intake.mostWords && text.hasSuffix("the end"))
    }

    /// What looks like one letter can be made of any number of marks. This one would keep the main thread busy for ten seconds.
    @Test func aLetterOfVeryManyMarksDoesNotGetThrough() {
        let letter = String(repeating: "\u{600}", count: 100_000) + "1"
        #expect(letter.count == 1)
        let words = InputTranscript(
            trackID: "mic", utterance: 1, revision: 1, state: "live", reason: nil, settled: letter, pending: "", words: [],
            startMicroseconds: 0, endMicroseconds: nil)
        guard case .event(.speech(.partial, let text, _)) = Intake.read(.inputTranscript(words)) else { return #expect(Bool(false)) }
        #expect(text.unicodeScalars.count == Intake.mostWords)
        #expect(Intake.read(app("maximus.action", ["text": .string(letter)])) == .unreadable)
        #expect(Intake.read(app("maximus.action", ["target": ["label": .string(letter)]])) == .unreadable)
        let families = Theirs.string(String(repeating: "👨‍👩‍👧‍👦", count: 2800))
        #expect(Intake.read(app("maximus.action", ["text": families])) == .unreadable)
        #expect(Intake.read(app("maximus.say", ["text": .string(String(repeating: "🇨🇭", count: 1000))])) == .unreadable)
    }

    @Test(arguments: ["Zürich e\u{301}", "👨‍👩‍👧‍👦🏴󠁧󠁢󠁳󠁣󠁴󠁿", "नमस्ते क्ष्म्य", "مُحَمَّدٌ", "ශ්‍රී ලංකාව", "\r\n\t"]) func ordinaryWordsGetThrough(_ text: String) {
        let long = String(repeating: text, count: 100)
        #expect(Intake.read(app("maximus.say", ["text": .string(long)])) == .event(.message(topic: "maximus.say", ["text": .string(long)])))
    }

    /// JSON has no such numbers, but the system's reader makes one from `-1e999`. The core could not be told of it.
    @Test(arguments: [Double.infinity, -.infinity, .nan]) func whatIsNoNumberDoesNotGetThrough(_ number: Double) {
        #expect(Intake.read(app("maximus.ready", ["v": 1, "resume": .double(number)])) == .unreadable)
        #expect(Intake.read(app("maximus.ready", ["v": 1, "resume": [.double(number)]])) == .unreadable)
    }

    /// As the client library reads them from the network, through the whole app.
    @Test(arguments: ["-9223372036854775808", "9223372036854775807", "18446744073709551615", "1e300", "-1e300", "1e999", "-1e999", "-0", "0.5"])
    @MainActor func noNumberOnTheWireEndsTheApp(_ number: String) throws {
        for (topic, data) in [
            ("maximus.task", "\"state\":\"working\",\"rev\":N,\"epoch\":N,\"ask\":N"), ("maximus.ready", "\"epoch\":N,\"resumed\":N,\"resume\":N"),
            ("maximus.say", "\"text\":\"a\",\"rev\":N"),
            ("maximus.action", "\"id\":\"a\",\"kind\":\"scroll\",\"frame\":N,\"display\":N,\"x\":N,\"y\":N,\"dx\":N,\"dy\":N"),
        ] {
            let frame = "{\"type\":\"app.event\",\"payload\":{\"topic\":\"\(topic)\",\"context_version\":0,\"data\":{\"task\":\"t\",\(data)}}}"
                .replacingOccurrences(of: "N", with: number)
            // The client library or the intake may refuse the whole message, and then there is nothing to go wrong.
            guard let body = try? ServerFrame(parsing: Data(frame.utf8)).body, case .event(let event) = body,
                case .event(let found) = Intake.read(event)
            else { continue }
            let wire = OneWire(), clock = ManualClock()
            let link = ServerConnection(clock: clock) { wire }
            let session = Session(
                core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: NoTargets(), input: StuckInput(),
                link: link, clock: clock, destination: "a test")
            session.connect()
            wire.onEvent?(.opened(WireLimits(picturesPerSecond: 4, pictureBytes: 100_000)))
            wire.onEvent?(found)
            #expect(!session.hasFailed)
            // Whatever it was, the next connection must work.
            wire.onEvent?(.lost("Gone"))
            wire.tracks = []
            session.connect()
            clock.advance(by: 1000)
            wire.onEvent?(.opened(WireLimits(picturesPerSecond: 4, pictureBytes: 100_000)))
            #expect(wire.tracks.first == "maximus.hello", "\(topic) \(number)")
        }
    }

    // MARK: How much in a second

    @Test func anHonestServerNeverWaits() {
        let start = ContinuousClock.now
        var allowance = Allowance(at: start)
        // A burst after a busy moment, and then sixty a second.
        for _ in 0..<300 { #expect(allowance.take(bytes: 500, at: start) == .zero) }
        for number in 1...6000 { #expect(allowance.take(bytes: 500, at: start + .seconds(2) + .milliseconds(number * 16)) == .zero) }
    }

    @Test(arguments: [(100, Allowance.messages), (Intake.messageBytes, Allowance.bytes / Double(Intake.messageBytes))])
    func aFloodIsHeldBack(bytes: Int, perSecond: Double) {
        let start = ContinuousClock.now
        var now = start, count = 0.0
        var allowance = Allowance(at: start)
        while now < start + .seconds(20) {
            now += allowance.take(bytes: bytes, at: now)
            count += 1
        }
        #expect(count <= perSecond * 20 + Allowance.messages * Allowance.burst + 1)
    }
}

@MainActor private final class NoTargets: TargetReading {
    func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) { reply(.nothing) }
}

@MainActor private final class OneWire: Wire {
    var onEvent: ((WireEvent) -> Void)?
    var hasPicture: Bool { false }
    var hasSound: Bool { false }
    var tracks: [String] = []
    let lastPicture = 0
    func takeBackPicture() -> Bool { false }
    func takeBackSound() -> Bool { false }
    func open(picturesAfter last: Int) {}
    func close() {}
    func send(track: String, _ message: MaximusKit.JSONValue) throws(WireError) { tracks.append(track) }
    var needsWhole: Bool { true }
    func send(picture: WirePicture, takenAt ms: UInt64) throws(WireError) -> Bool { true }
    func send(sound: [Float]) throws(WireError) {}
}
