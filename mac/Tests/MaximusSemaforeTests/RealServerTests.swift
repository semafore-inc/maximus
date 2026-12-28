import CoreGraphics
import Foundation
import ImageIO
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import SemaforeClient
import Testing

@testable import MaximusSemafore

/// The app against the real server, over a real connection on this computer. The model, the screen, the sound and the
/// computer that is worked on are made up.
@MainActor @Suite(.serialized, .enabled(if: RealServer.python != nil, RealServer.missing), .timeLimit(.minutes(2)))
struct RealServerTests {
    @Test func typedWordsBecomeAClickAndAnAnswer() async throws {
        let server = try await RealServer(["answers": .array([.string(WholeApp.click("Bar") + "done \"It is a bar chart now.\"")])])
        let app = WholeApp(try server.place)
        try await app.connected()
        app.session.submit("Make it a bar chart")
        try await eventually { app.world.chart == .bar }
        app.screen.give()
        try await eventually { app.session.reply == "It is a bar chart now." }
        try await eventually { !app.session.isCapturing }
        #expect(!app.session.isCapturing)
        #expect(server.questions.first?.contains("Make it a bar chart") == true)
        let picture = try #require(server.pictures.first)
        #expect(picture["picture"]?.int == 1 && picture["kind"]?.string == "image/jpeg")
        app.session.shutDown()
    }

    /// What `maximus-server --demo` does, and what the README lets people try first.
    @Test func theStandInShowsTheWordsAndClicksNothing() async throws {
        let server = try await RealServer(["demo": true])
        let app = WholeApp(try server.place)
        try await app.connected()
        for words in ["hello", "hello again"] {
            app.session.submit(words)
            try await eventually { app.session.drawings.last?.action.text == words && !app.session.isCapturing }
        }
        #expect(app.input.performed.isEmpty && app.session.problem == nil)
        app.session.shutDown()
    }

    /// The contract wants one clock for pictures, words and the pointer.
    @Test func picturesCarryTheTimeOfTheAppsClock() async throws {
        let server = try await RealServer()
        let app = WholeApp(try server.place)
        try await app.connected()
        try await Task.sleep(for: .milliseconds(300))
        let before = app.clock.nowMs
        app.session.submit("Look")
        let after = app.clock.nowMs
        try await eventually { !server.pictures.isEmpty }
        let at = try #require(server.pictures[0]["at"]?.int)
        #expect(at + 5 >= Int(before) && at <= Int(after) + 5, "\(at) is not between \(before) and \(after)")
        app.session.shutDown()
    }

    @Test func noPictureLeavesBeforeOrAfterARequest() async throws {
        let server = try await RealServer(["then": "done"])
        let app = WholeApp(try server.place)
        try await app.connected()
        app.screen.give()
        try await Task.sleep(for: .milliseconds(300))
        #expect(server.pictures.isEmpty)
        app.session.submit("Hello")
        try await eventually { !server.pictures.isEmpty && !app.session.isCapturing }
        let count = server.pictures.count
        for _ in 0..<5 {
            app.screen.give()
            try await Task.sleep(for: .milliseconds(100))
        }
        #expect(server.pictures.count == count)
        app.session.shutDown()
    }

    @Test func theTokenOpensTheDoorAndAWrongOneDoesNot() async throws {
        let word = "made-up-" + UUID().uuidString
        let server = try await RealServer(["token": .string(word)])
        for wrong in [nil, try ServerToken("wrong-" + word)] {
            let app = WholeApp(try server.place, token: wrong)
            app.session.connect()
            try await eventually { if case .refused = app.session.linkState { true } else { false } }
            #expect(app.session.words.state == "Not connected")
            #expect(app.session.log.allSatisfy { !$0.contains(word) })
            app.session.shutDown()
        }
        let app = WholeApp(try server.place, token: try ServerToken(word))
        try await app.connected()
        app.session.shutDown()
    }

    @Test func theSameTaskGoesOnAfterALostConnection() async throws {
        let server = try await RealServer(["answers": .array([.string(WholeApp.click("Bar"))]), "then": "done \"Finished.\""])
        // The connection goes through a relay here, so that it can break while the server stays.
        let relay = try await Relay(to: server.port)
        let app = WholeApp(try ServerPlace("127.0.0.1:\(relay.port)"))
        try await app.connected()
        app.session.submit("Make it a bar chart")
        try await eventually { app.world.chart == .bar }
        relay.cut()
        try await eventually { if case .tryingAgain = app.session.linkState { true } else { false } }
        #expect(app.session.words.state == "Trying again")
        try await eventually { app.session.linkState == .connected && app.session.bar != .offline }
        for _ in 0..<50 where app.session.reply.isEmpty {
            app.screen.give()
            try await Task.sleep(for: .milliseconds(200))
        }
        #expect(!app.session.reply.isEmpty && !app.session.isCapturing)
        // An older server sees that the new pictures are newer than the click, so it can tell that the click worked. One with the
        // live view has to delete its pictures when the connection ends, so it has none from before the click and says so.
        let unsure = ["I could not confirm that it worked. Please have a look.", "I clicked \"Bar\". I cannot tell whether that worked, so please check."]
        #expect(server.hasLiveView ? unsure.contains(app.session.reply) : app.session.reply == "Finished.", "\(app.session.reply)")
        let numbers = server.pictures.compactMap { $0["picture"]?.int }
        #expect(numbers.count > 1 && zip(numbers, numbers.dropFirst()).allSatisfy(<), "\(numbers)")
        #expect(app.input.performed.count == 1, "the click must not be repeated")
        #expect(server.questions.filter { $0.contains("Make it a bar chart") }.count == 1)
        app.session.shutDown()
    }

    @Test func aServerThatStartsLaterIsFound() async throws {
        let first = try await RealServer()
        let port = first.port
        let app = WholeApp(try first.place)
        try await app.connected()
        first.end()
        try await eventually { app.session.bar == .offline }
        // Once the first new try has failed.
        try await eventually { app.session.linkState == .tryingAgain("The server does not answer") }
        let second = try await RealServer(["port": .number(Double(port)), "answers": .array([.string(WholeApp.click("Bar"))])])
        try await eventually(within: 40) { app.session.linkState == .connected && app.session.bar != .offline }
        app.session.submit("Make it a bar chart")
        try await eventually { app.world.chart == .bar }
        app.session.shutDown()
        second.end()
    }

    /// A picture that cannot leave, because the server takes nothing from the network any more.
    private func stuckPicture() async throws -> (server: RealServer, link: ServerConnection, wires: Wires, number: Int)? {
        let server = try await RealServer()
        let wires = Wires()
        let link = ServerConnection(encoder: BigPictures(), clock: SystemClock()) { [place = try server.place] in
            wires.add(SemaforeWire(place: place, token: nil))
        }
        link.onEvent = { if case .connection(let up) = $0 { wires.isUp = up } }
        link.connect()
        try await eventually { wires.isUp }
        server.freeze()
        var number = 0
        while wires.isUp {
            number += 1
            link.send(CapturedFrame(number: number, display: 1, image: FakeScreen.picture(shade: 0.5)!, changed: [], isFull: true))
            try await Task.sleep(for: .milliseconds(270))
            guard wires.last?.hasPicture == true else { continue }
            // One that is only slow to leave does not count as stuck.
            try await Task.sleep(for: .milliseconds(500))
            if wires.isUp, wires.last?.hasPicture == true { return (server, link, wires, number) }
        }
        // On a busy Mac the client may give up on the silent server before the network is full.
        link.disconnect()
        server.end()
        return nil
    }

    /// The network takes nothing any more, so pictures pile up in the client library.
    @Test(arguments: [Dropping.password, .stopped, .appHidden, .requestOver])
    func aDroppedPictureNeverArrives(why: Dropping) async throws {
        var found = try await stuckPicture()
        for _ in 0..<3 where found == nil { found = try await stuckPicture() }
        let (server, link, wires, number) = try #require(found, "the connection always ended before the network was full")
        let stuck = wires.pictures
        link.drop(why)
        try await Task.sleep(for: .milliseconds(400))
        server.thaw()
        try await eventually { wires.isUp && wires.count == 2 }
        // What comes later does arrive, with the number after the one that was dropped.
        link.send(CapturedFrame(number: number + 1, display: 1, image: FakeScreen.picture(shade: 0.5)!, changed: [], isFull: true))
        try await eventually { server.pictures.contains { $0["picture"]?.int == stuck + 1 } }
        try await Task.sleep(for: .milliseconds(500))
        #expect(wires.count == 2, "it needs a new connection for that")
        #expect(!server.pictures.contains { $0["picture"]?.int == stuck }, "picture \(stuck) was dropped")
        link.disconnect()
    }

    /// The client library itself: what only waits comes back, and the numbers have no holes and never start again.
    @Test func waitingMediaComesBackAndNumbersGoOn() async throws {
        let server = try await RealServer()
        let place = try server.place
        let picture = BigPictures.jpeg(1000)
        let clock = SystemClock()
        func connect(after last: Int) async throws -> SemaforeWire {
            let wire = SemaforeWire(place: place, token: nil)
            var isUp = false
            wire.onEvent = { if case .opened = $0 { isUp = true } }
            wire.open(picturesAfter: last)
            try await eventually { isUp }
            return wire
        }
        let first = try await connect(after: 0)
        #expect(first.lastPicture == 0 && !first.takeBackPicture() && !first.takeBackSound())
        _ = try first.send(picture: .still(picture), takenAt: clock.nowMs)
        try await eventually { !first.hasPicture }
        // The server takes only so many a second, so this one has to wait.
        _ = try first.send(picture: .still(picture), takenAt: clock.nowMs)
        #expect(first.hasPicture)
        #expect(!first.takeBackPicture() && !first.hasPicture && first.lastPicture == 1)
        try await Task.sleep(for: .milliseconds(1200))
        _ = try first.send(picture: .still(picture), takenAt: clock.nowMs)
        try await eventually { server.pictures.count == 2 }
        #expect(first.lastPicture == 2)
        _ = try first.send(picture: .still(picture), takenAt: clock.nowMs)
        first.close()
        #expect(first.lastPicture == 2, "the last one never left")
        let second = try await connect(after: first.lastPicture)
        _ = try second.send(picture: .still(picture), takenAt: clock.nowMs)
        try await eventually { server.pictures.count == 3 }
        try await Task.sleep(for: .milliseconds(1200))
        #expect(server.pictures.compactMap { $0["picture"]?.int } == [1, 2, 3], "neither the first one that waited nor the last one")
        second.close()
    }

    /// The person presses Stop while nothing gets through. The server must hear of it all the same, and of the step.
    @Test func stopReachesTheServerAlthoughAPictureIsStuck() async throws {
        let server = try await RealServer(["answers": .array([.string(WholeApp.click("Bar"))])])
        var wires: [CloggedWire] = []
        let clock = SystemClock()
        let link = ServerConnection(clock: clock) { [place = try server.place] in
            wires.append(CloggedWire(SemaforeWire(place: place, token: nil)))
            return wires.last!
        }
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        let screen = FakeScreen(), input = StuckInput()
        let session = Session(
            core: RustCore(), screen: screen, microphone: FakeMicrophone(), targets: computer, input: input, link: link,
            clock: clock, destination: "a test", speed: .fast)
        session.connect()
        try await eventually { session.linkState == .connected && session.bar != .offline }
        session.submit("Make it a bar chart")
        try await eventually { input.count == 1 }
        wires[0].isClogged = true
        screen.give()
        try await eventually { wires[0].hasPicture }
        session.stop()
        // It tells of a stop before its turn, so the result can come after it.
        try await eventually(within: 10) { server.lines.contains { $0["control"] == "stop" } && server.lines.contains { $0["result"] != nil } }
        #expect(wires.count == 2, "it needs a new connection for that")
        let heard = server.lines.filter { $0["control"] == "stop" || $0["result"] != nil }
        #expect(heard.contains { $0["control"] == "stop" && $0["epoch"]?.int == 2 })
        #expect(heard.contains { $0["result"] != nil && $0["epoch"]?.int == 1 })
        session.shutDown()
    }

    @Test func aServerThatHearsNothingKeepsTheMicrophoneOff() async throws {
        let server = try await RealServer()
        guard server.saysVoice else { return print("VOICE IS NOT TESTED: this server does not say whether it can hear") }
        let app = WholeApp(try server.place)
        try await app.connected()
        // The connection stands a moment before the server has said what it can do.
        try await eventually {
            app.session.setMicrophone(on: true)
            return app.session.problem?.contains("cannot hear you") == true
        }
        #expect(app.session.microphone == .off && !app.microphone.isOn)
        app.session.shutDown()
    }

    @Test func theMicrophoneFollowsTheRecogniserOfTheServer() async throws {
        let server = try await RealServer(["speech": [[["at_ms": 300, "settled": "make this"]]]])
        guard server.saysWhenItStopsHearing, server.hearsLiveWords else { return print("maximus.voice IS NOT TESTED: this server does not know it") }
        let app = WholeApp(try server.place)
        try await app.connected()
        try await eventually { app.isReady }
        app.session.setMicrophone(on: true)
        #expect(app.microphone.isOn)
        try server.hears(false)
        try await eventually { app.session.problem == HeardHere.stoppedHearing }
        #expect(!app.microphone.isOn && app.session.voiceWords == "No voice")
        try server.hears(true)
        try await eventually { app.microphone.isOn }
        #expect(app.session.problem == nil)
        app.session.shutDown()
    }

    @Test func spokenWordsWaitForTheEndBeforeAnOrdinaryButton() async throws {
        let server = try await RealServer([
            "answers": .array(["wait"] + Array(repeating: .string(WholeApp.click("Bar") + "done \"It is a bar chart now.\""), count: 3)),
            "speech": [[
                ["at_ms": 300, "pending": "make this"], ["at_ms": 900, "settled": "make this", "pending": " a bar chart"],
                ["at_ms": 1500, "settled": " a bar chart please"],
            ]],
        ])
        guard server.hearsLiveWords else { return print("LIVE SPEECH IS NOT TESTED: it needs a newer semafore than 0.1.1") }
        let app = WholeApp(try server.place)
        try await app.connected()
        app.session.setMicrophone(on: true)
        app.microphone.hear()
        for _ in 0..<60 {
            app.microphone.hear(FakeMicrophone.hum(800))
            if app.world.chart == .bar { break }
            try await Task.sleep(for: .milliseconds(50))
        }
        #expect(app.world.chart != .bar, "the recogniser has not ended the sentence")
        for _ in 0..<40 {
            app.microphone.hear(FakeMicrophone.hum(800, loudness: 0.001))
            try await Task.sleep(for: .milliseconds(50))
        }
        try await eventually(within: 10) { app.world.chart == .bar }
        app.session.shutDown()
    }
}

/// Remembers the connections that a link made.
@MainActor final class Wires {
    private var all: [SemaforeWire] = []
    /// Whether the link has said that it is connected.
    var isUp = false
    var last: SemaforeWire? { all.last }
    var count: Int { all.count }
    /// How many pictures the newest one was given.
    var pictures: Int { last?.given ?? 0 }
    func add(_ wire: SemaforeWire) -> SemaforeWire {
        all.append(wire)
        return wire
    }
}

/// Pictures of 200 KB that need no work.
@MainActor final class BigPictures: PictureEncoding {
    /// A real one, because the server reads its size. What follows its end means nothing.
    static func jpeg(_ bytes: Int) -> Data {
        let data = NSMutableData()
        let file = CGImageDestinationCreateWithData(data, "public.jpeg" as CFString, 1, nil)!
        CGImageDestinationAddImage(file, FakeScreen.picture(shade: 0.5)!, nil)
        CGImageDestinationFinalize(file)
        return data as Data + Data(repeating: 7, count: bytes)
    }
    func encode(_ image: CGImage, _ order: PictureOrder, reply: @escaping @MainActor (EncodedPicture?) -> Void) {
        reply(EncodedPicture(.still(Self.jpeg(200_000))))
    }
}

/// A computer that never says how a step ended.
@MainActor final class StuckInput: InputPerforming {
    var count = 0
    func perform(_ action: Action, expecting: ControlReading?, reply: StepReply) { count += 1 }
    func releaseAll() {}
}

/// A real connection, until nothing that is handed over leaves any more. A real network does that only when its buffers are
/// full, which takes a different time in each run. `aDroppedPictureNeverArrives` waits for that.
@MainActor final class CloggedWire: Wire {
    private let real: SemaforeWire
    var isClogged = false
    private var waits = (picture: false, sound: false)
    init(_ real: SemaforeWire) { self.real = real }

    var onEvent: ((WireEvent) -> Void)? {
        get { real.onEvent }
        set { real.onEvent = newValue }
    }
    var hasPicture: Bool { waits.picture || real.hasPicture }
    var hasSound: Bool { waits.sound || real.hasSound }
    var lastPicture: Int { real.lastPicture }
    func open(picturesAfter last: Int) { real.open(picturesAfter: last) }
    func takeBackPicture() -> Bool { real.takeBackPicture() || waits.picture }
    func takeBackSound() -> Bool { real.takeBackSound() || waits.sound }
    func close() { real.close() }
    func send(track: String, _ message: MaximusKit.JSONValue) throws(WireError) { if !isClogged { try real.send(track: track, message) } }
    var needsWhole: Bool { real.needsWhole }
    func send(picture: WirePicture, takenAt ms: UInt64) throws(WireError) -> Bool {
        guard isClogged else { return try real.send(picture: picture, takenAt: ms) }
        waits.picture = true
        return true
    }
    func send(sound: [Float]) throws(WireError) { if isClogged { waits.sound = true } else { try real.send(sound: sound) } }
}
