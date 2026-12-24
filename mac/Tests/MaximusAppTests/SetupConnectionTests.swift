import Foundation
import MaximusDemo
import MaximusKit
import MaximusSetup
import MaximusUI
import MaximusUpdate
import Testing

@testable import MaximusApp

/// How setup and the updates see the real practice window. Everything in it is made up, and no window is shown.
@MainActor @Suite struct SetupConnectionTests {
    let clock = ManualClock()
    let model: AppModel
    let connection: SetupConnection

    init() {
        let model = AppModel(store: MemorySettings(), permissions: FakePermissions(), clock: clock, liveObstacle: "Practice only") { _ in
            throw CocoaError(.featureUnsupported)
        }
        self.model = model
        let updates = Updates(bundle: Bundle(for: ManualClock.self), clock: clock) { model.doing }
        connection = SetupConnection(model: model, updates: updates, showPractice: {}, showSettings: {})
    }

    private func start() throws -> (practice: any SetupPractice, stops: Int) {
        let practice = try #require(connection.practice)
        practice.play()
        clock.advance(by: 2000)
        #expect(practice.isPlaying)
        return (practice, practice.stops)
    }

    @Test func stopInTheBarCounts() throws {
        let (practice, before) = try start()
        model.press(.stop)
        #expect(practice.stops > before && !practice.isPlaying)
    }

    @Test func escapeTwiceCounts() throws {
        let (practice, before) = try start()
        model.escape()
        clock.advance(by: 100)
        model.escape()
        #expect(practice.stops > before && !practice.isPlaying)
    }

    @Test func aTaskThatEndsByItselfCountsAsFinished() throws {
        let (practice, before) = try start()
        let finished = practice.finishedTasks
        for _ in 0..<3000 where practice.isPlaying { clock.advance(by: 20) }
        #expect(!practice.isPlaying && practice.finishedTasks == finished + 1 && practice.stops == before)
    }

    /// Its buttons stop what runs first, and one of the stories plays a stop.
    @Test func anotherStoryIsNoStop() throws {
        for story in Story.chapters.dropFirst() {
            let (practice, before) = try start()
            model.session.stop()
            model.demo?.server.play(story)
            #expect(practice.isPlaying || practice.stops <= before)
            for _ in 0..<6000 where practice.isPlaying { clock.advance(by: 20) }
            #expect(practice.stops <= before, "\(story.id)")
        }
    }

    @Test func leavingEndsTheTask() throws {
        let (practice, _) = try start()
        practice.halt()
        #expect(!practice.isPlaying)
    }

    @Test func updatesWaitForWorkAndForTheMicrophone() throws {
        #expect(model.doing == .nothing)
        model.session.toggleMicrophone()
        #expect(model.session.microphone == .on && model.doing == .working, "it listens, also before the first word")
        model.session.toggleMicrophone()
        #expect(model.doing == .nothing)
        let (practice, _) = try start()
        #expect(model.doing == .working)
        practice.halt()
    }

    @Test func aHiddenAppReachesTheSettings() {
        connection.change { $0.hiddenApps = ["com.example.bank"] }
        #expect(model.settings.hiddenApps == ["com.example.bank"])
    }
}
