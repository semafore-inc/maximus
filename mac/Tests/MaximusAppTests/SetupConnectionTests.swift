import Foundation
import MaximusDemo
import MaximusKit
import MaximusSetup
import MaximusUpdate
import Testing

@testable import MaximusApp
@testable import MaximusUI

/// How setup and the updates see the app. Everything in it is made up, and no window is shown.
@MainActor @Suite struct SetupConnectionTests {
    let clock = ManualClock()
    let demo: Demo
    let model: AppModel
    let connection: SetupConnection

    init() {
        let demo = Demo(clock: clock)
        var settings = AppSettings()
        settings.destination = .server(address: "maximus.example.com")
        let model = AppModel(
            store: MemorySettings(settings), permissions: FakePermissions(.all()), clock: clock, canConnect: true, waitsForBar: false
        ) { _ in LiveComputer(session: demo.session, tryOut: nil, start: {}, end: {}) }
        (self.demo, self.model) = (demo, model)
        connection = SetupConnection(
            model: model, updates: Updates(bundle: Bundle(for: ManualClock.self), clock: clock, giveSignIns: {}) { model.doing }, showSettings: {})
    }

    /// It is on all day. An update would otherwise never come.
    @Test func updatesWaitForWorkButNotForTheMicrophone() throws {
        #expect(model.doing == .nothing)
        model.toggleMicrophone()
        #expect(model.session.microphone == .on && model.doing == .nothing)
        demo.server.play(try #require(Story.chapters.first))
        clock.advance(by: 2000)
        #expect(demo.server.isPlaying && model.doing == .working)
        model.press(.stop)
        #expect(model.doing == .nothing)
    }

    /// One download for setup and Settings, or it would load twice.
    @Test func setupAndSettingsShareTheDownload() {
        #expect(connection.hearing == nil)
        let files = FakeHearingFiles(.ready)
        let model = AppModel(store: MemorySettings(), permissions: FakePermissions(), clock: clock, hearing: files) { [demo] _ in
            LiveComputer(session: demo.session, tryOut: nil, start: {}, end: {})
        }
        let connection = SetupConnection(
            model: model, updates: Updates(bundle: Bundle(for: ManualClock.self), clock: clock, giveSignIns: {}) { model.doing }, showSettings: {})
        #expect(connection.hearing === files && model.hearing === files)
    }

    /// The download alone is not enough: only the app knows what it sends.
    @Test func onlyAnswersAreHeardHereUntilTheAppSaysOtherwise() {
        func connection(_ heard: (() -> HeardHere)?) -> SetupConnection {
            let make: (LiveWish) -> LiveComputer = { [demo] _ in LiveComputer(session: demo.session, tryOut: nil, start: {}, end: {}) }
            let files = FakeHearingFiles(.ready)
            let model = heard.map {
                AppModel(store: MemorySettings(), permissions: FakePermissions(), clock: clock, hearing: files, heardHere: $0, makeLive: make)
            } ?? AppModel(store: MemorySettings(), permissions: FakePermissions(), clock: clock, hearing: files, makeLive: make)
            return SetupConnection(
                model: model, updates: Updates(bundle: Bundle(for: ManualClock.self), clock: clock, giveSignIns: {}) { model.doing }, showSettings: {})
        }
        #expect(connection(nil).heardHere == .answers)
        var heard = HeardHere.answers
        let changing = connection { heard }
        heard = .everything
        #expect(changing.heardHere == .everything, "it is asked each time")
    }

    @Test func aHiddenAppReachesTheSettings() {
        connection.change { $0.hiddenApps = ["com.example.bank"] }
        #expect(model.settings.hiddenApps == ["com.example.bank"])
    }

    /// The person finishes setup, and nothing else has to be pressed.
    @Test func afterSetupItListensWithoutAPress() {
        demo.server.onEvent?(.ready(["v": 1, "epoch": 1]))
        #expect(model.session.microphone == .off, "not while setup explains it")
        connection.change { $0.finishedSetup = true }
        #expect(model.session.microphone == .on)
    }
}
