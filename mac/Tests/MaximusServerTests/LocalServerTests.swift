import Foundation
import MaximusKit
import MaximusLink
import Testing

@testable import MaximusServer

@Suite(.serialized) @MainActor struct LocalServerTests {
    @Test func startsAndAnswersAndEndsWithTheWish() async throws {
        let stage = try Stage()
        #expect(stage.server.state == .off)
        stage.server.run(Stage.wish)
        #expect(stage.server.state == .starting)
        #expect(await stage.until { stage.server.state == .running })
        let start = try #require(stage.starts.first)
        #expect(stage.isAlive(start.pid))
        stage.server.run(nil)
        #expect(stage.server.state == .off)
        #expect(await stage.until { !stage.isAlive(start.pid) })
        await stage.clear()
    }

    /// A program that takes the port right after a crash must not get the token and the pictures.
    @Test func nobodyIsLedToAPortThatIsNoLongerOurs() async throws {
        let stage = try Stage()
        stage.server.run(Stage.wish)
        #expect(await stage.until { stage.server.state == .running })
        #expect(stage.server.openDoor != nil)
        kill(try #require(stage.starts.first).pid, SIGSTOP)
        #expect(stage.server.openDoor != nil, "it is slow, and still ours")
        kill(try #require(stage.starts.first).pid, SIGKILL)
        #expect(await stage.until { stage.server.openDoor == nil })
        await stage.clear()
    }

    @Test func theKeyComesOverTheInputAndNowhereElse() async throws {
        let stage = try Stage(key: "a-key-that-nobody-may-see")
        stage.server.run(Stage.wish)
        #expect(await stage.until { stage.server.state == .running })
        let start = try #require(stage.starts.first)
        #expect(start.key == "a-key-that-nobody-may-see")
        #expect(!start.arguments.joined().contains(start.key))
        #expect(!start.environment.values.joined().contains(start.key))
        #expect(try !String(contentsOf: stage.places.log, encoding: .utf8).contains(start.key))
        #expect(start.token.count >= 24)
        #expect(!start.arguments.joined().contains(start.token) && !start.environment.values.joined().contains(start.token))
        await stage.clear()
    }

    @Test func theEntryHasTheTokenOfThisStart() async throws {
        let stage = try Stage()
        stage.server.run(Stage.wish)
        let entrance = try await stage.server.entry.enter()
        let start = try #require(stage.starts.first)
        let port = try #require(start.arguments.firstIndex(of: "--port").map { start.arguments[$0 + 1] })
        #expect(entrance.access.place == (try ServerPlace("ws://127.0.0.1:\(port)")))
        #expect(entrance.access.token == (try ServerToken(start.token)))
        #expect(stage.server.entry.isOnThisMac)
        await stage.clear()
    }

    @Test func anotherModelIsANewStartWithANewToken() async throws {
        let stage = try Stage()
        stage.server.run(Stage.wish)
        #expect(await stage.until { stage.server.state == .running })
        stage.server.run(Stage.wish)  // the same one again changes nothing
        #expect(stage.server.state == .running)
        stage.server.run(LocalWish(model: .hosted("inkling-2-small"), usdPerDay: 5))
        #expect(stage.server.door == nil)
        #expect(await stage.until { stage.server.state == .running })
        let starts = stage.starts
        #expect(starts.count == 2)
        #expect(starts[1].environment["MAXIMUS_MODEL_FILE"]?.hasSuffix("inkling-2-small.json") == true)
        #expect(starts[0].token != starts[1].token)
        #expect(!stage.isAlive(starts[0].pid))
        await stage.clear()
    }

    @Test func oneThatIsKilledComesBack() async throws {
        let stage = try Stage()
        stage.server.run(Stage.wish)
        #expect(await stage.until { stage.server.state == .running })
        let first = try #require(stage.starts.first)
        kill(first.pid, SIGKILL)
        #expect(await stage.until { stage.starts.count == 2 && stage.server.state == .running })
        await stage.clear()
    }

    @Test func oneThatEndsWithoutAWordIsTriedAgain() async throws {
        let stage = try Stage(key: "silent")
        stage.server.run(Stage.wish)
        #expect(await stage.until { stage.starts.count >= 3 })
        #expect(stage.server.state != .running)
        await stage.clear()
    }

    @Test func whatItSaysIsShownAndItIsNotTriedAgain() async throws {
        let stage = try Stage(key: "refused")
        stage.server.run(Stage.wish)
        #expect(await stage.until { stage.server.state == .failed("the service does not take this key") })
        try await Task.sleep(for: .milliseconds(300))
        #expect(stage.starts.count == 1)
        await #expect(throws: EntryProblem(.refused("the service does not take this key"))) { try await stage.server.entry.enter() }
        // A new key is a new try.
        try stage.server.save(ModelKey("good"), for: .usual)
        #expect(await stage.until { stage.server.state == .running })
        await stage.clear()
    }

    @Test func withoutAKeyItAsksForOne() async throws {
        let stage = try Stage(key: nil)
        #expect(!stage.server.hasKey(for: .usual))
        stage.server.run(Stage.wish)
        #expect(stage.server.state == .needsKey)
        await #expect(throws: EntryProblem(.refused(LocalState.needsKeyWords))) { try await stage.server.entry.enter() }
        try stage.server.save(ModelKey("good"), for: .usual)
        #expect(stage.server.hasKey(for: .usual))
        #expect(await stage.until { stage.server.state == .running })
        try stage.server.save(nil, for: .usual)
        #expect(stage.server.state == .needsKey)
        await stage.clear()
    }

    @Test func aModelOfOnesOwnNeedsNoKeyAndGetsNoOther() async throws {
        let stage = try Stage(key: "for-openrouter-only")
        stage.server.run(LocalWish(model: .own(OwnModel(address: "http://127.0.0.1:8000/v1", name: "mine")), usdPerDay: 5))
        #expect(await stage.until { stage.server.state == .running })
        #expect(stage.starts.first?.key == "")
        await stage.clear()
    }

    @Test func aCopyWithoutAServerSaysSo() throws {
        let stage = try Stage(hasFiles: false)
        stage.server.run(Stage.wish)
        guard case .failed(let why) = stage.server.state else { Issue.record("it should have failed"); return }
        #expect(why.contains("no server in it"))
        try? FileManager.default.removeItem(at: stage.folder)
    }

    @Test func oneThatNeverAnswersIsEnded() async throws {
        let stage = try Stage(key: "never", timing: .init(start: .seconds(1), look: .milliseconds(20), lived: .seconds(5), pauses: [.milliseconds(50)]))
        stage.server.run(Stage.wish)
        #expect(await stage.until { stage.starts.count == 2 })
        #expect(await stage.until { !stage.isAlive(stage.starts[0].pid) })
        await stage.clear()
    }

    @Test func onlyThePersonCanReadTheFiles() async throws {
        let stage = try Stage()
        stage.server.run(Stage.wish)
        #expect(await stage.until { stage.server.state == .running })
        func rights(_ url: URL) throws -> Int? { try FileManager.default.attributesOfItem(atPath: url.path)[.posixPermissions] as? Int }
        #expect(try rights(stage.places.log) == 0o600)
        #expect(try rights(stage.places.log.deletingLastPathComponent()) == 0o700)
        #expect(try rights(stage.places.spent.deletingLastPathComponent()) == 0o700)
        await stage.clear()
    }
}

/// With the server that `scripts/build-server.sh` has made, if it is there. Nothing leaves this Mac: the model is one at a closed port.
@Suite struct BundledServerTests {
    static let files = ServerFiles(
        folder: URL(filePath: #filePath).deletingLastPathComponent().appending(path: "../../.server/\(ServerFiles.kind)").standardizedFileURL)

    @Test(.enabled(if: FileManager.default.isExecutableFile(atPath: files.python.path))) @MainActor func theRealOneStartsAndAnswers() async throws {
        let stage = try Stage()
        let server = LocalServer(files: Self.files, places: stage.places, keys: MemoryModelKeys())
        server.run(LocalWish(model: .own(OwnModel(address: "http://127.0.0.1:9/v1", name: "nobody", kind: "qwen4-35b-fp8")), usdPerDay: 5))
        let latest = ContinuousClock.now + .seconds(60)
        while server.state == .starting, ContinuousClock.now < latest { try await Task.sleep(for: .milliseconds(50)) }
        #expect(server.state == .running)
        server.run(nil)
        await stage.clear()
    }
}
