import MaximusDemo
import MaximusKit
import MaximusLink
import Testing

@testable import MaximusSemafore

/// The live view against the real server, over a real connection on this computer. The screen and the model are made up.
/// A server that does not have it yet must be told so, and gets pictures for requests only.
@MainActor @Suite(.serialized, .enabled(if: RealServer.python != nil, RealServer.missing), .timeLimit(.minutes(2)))
struct RealLiveViewTests {
    private func start(_ options: [String: JSONValue] = [:]) async throws -> (server: RealServer, app: WholeApp) {
        let server = try await RealServer(options)
        let app = WholeApp(try server.place, settings: ["view": "live"])
        app.session.sendingIsShown(true)
        try await app.connected()
        return (server, app)
    }

    @Test func picturesComeWithoutARequestAndEndWithAPause() async throws {
        let (server, app) = try await start()
        defer { app.session.shutDown() }
        guard server.hasLiveView else {
            try await Task.sleep(for: .milliseconds(300))
            app.screen.give()
            try await Task.sleep(for: .milliseconds(300))
            #expect(server.pictures.isEmpty && !app.session.isCapturing, "an older server")
            return
        }
        try await eventually { app.session.isCapturing }
        for count in 1...3 {
            app.screen.give()
            try await eventually { server.pictures.count >= count }
        }
        #expect(server.questions.isEmpty, "a picture never starts a task")
        #expect(server.views.last == "live")

        app.session.pauseScreen(true)
        #expect(!app.session.isCapturing)
        try await eventually { server.views.last == "off" }
        let count = server.pictures.count
        app.screen.give()
        try await Task.sleep(for: .milliseconds(400))
        #expect(server.pictures.count == count)

        app.session.pauseScreen(false)
        try await eventually { app.session.isCapturing && server.views.last == "live" }
        app.screen.give()
        try await eventually { server.pictures.count > count }
    }

    /// Nothing moves on the screen here, so the server would have no picture until something does.
    @Test func afterForgettingTheServerSeesAStillScreenAgain() async throws {
        let (server, app) = try await start()
        defer { app.session.shutDown() }
        guard server.hasLiveView else { return }
        try await eventually { server.pictures.count == 1 }
        app.session.clearMemory()
        try await eventually(within: 10) { server.pictures.count == 2 }
        #expect(app.session.isCapturing)
    }

    /// The core gives up on a server that confirms nothing for 15 seconds. The real one has to confirm in time, with its own
    /// numbers for the pictures.
    @Test func theServersConfirmationsKeepItOn() async throws {
        let (server, app) = try await start()
        defer { app.session.shutDown() }
        guard server.hasLiveView else { return }
        try await eventually { app.session.isCapturing }
        for _ in 0..<40 {
            app.screen.give()
            try await Task.sleep(for: .milliseconds(500))
        }
        #expect(app.session.isCapturing, "\(app.session.looking)")
        // An older server library takes one picture a second at most.
        #expect(server.pictures.count >= (server.takesAreas ? 38 : 18))
    }

    @Test func aRequestInTheLiveViewIsAnsweredAndTheViewGoesOn() async throws {
        let (server, app) = try await start(["answers": .array([.string(WholeApp.click("Bar") + "done \"It is a bar chart now.\"")])])
        defer { app.session.shutDown() }
        guard server.hasLiveView else { return }
        try await eventually { app.session.isCapturing }
        app.screen.give()
        try await eventually { !server.pictures.isEmpty }
        app.session.submit("Make it a bar chart")
        try await eventually { app.world.chart == .bar }
        app.screen.give()
        try await eventually { app.session.reply == "It is a bar chart now." }
        try await Task.sleep(for: .milliseconds(300))
        #expect(app.session.isCapturing, "the end of a request does not end the live view")
    }
}
