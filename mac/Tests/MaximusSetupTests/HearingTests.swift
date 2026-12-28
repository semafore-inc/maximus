import MaximusKit
import Testing

@testable import MaximusSetup

/// The download that speech needs, at the page about the microphone. Nothing here loads anything.
@MainActor @Suite struct HearingTests {
    nonisolated static let missing = HearingFilesState.missing(left: 707_000_000, of: 707_000_000)
    let host = PretendHost()

    private func model(_ state: HearingFilesState?, microphone: PermissionState = .allowed) -> (SetupModel, FakeHearingFiles?) {
        let files = state.map(FakeHearingFiles.init)
        host.hearing = files
        host.fakes.states[.microphone] = microphone
        let model = SetupModel(host: host, store: MemoryProgress(), apps: PretendApps(), place: .installed)
        model.go(to: .microphone)
        return (model, files)
    }

    /// First the microphone, then what it needs: one question at a time.
    @Test func itIsOfferedOnceTheMicrophoneIsAllowed() {
        #expect(model(Self.missing).0.hearing != nil)
        #expect(model(Self.missing, microphone: .notYet).0.hearing == nil)
        #expect(model(Self.missing, microphone: .refused).0.hearing == nil)
    }

    @Test(arguments: [PermissionState.notYet, .refused]) func whatAlreadyLoadsCanAlwaysBePaused(microphone: PermissionState) {
        #expect(model(.loading(done: 1, of: 2), microphone: microphone).0.hearing?.button?.press == .pause)
    }

    @Test func nothingIsOfferedWhereItCannotWork() {
        #expect(model(.impossible).0.hearing == nil && model(nil).0.hearing == nil)
    }

    @Test func laterLoadsNothingAndGoesOn() throws {
        let (model, files) = model(Self.missing)
        model.leaveHearing()
        #expect(host.settings.finishedSetup, "it was the last step")
        for _ in SetupStep.allCases { model.goOn() }
        #expect(try #require(files).calls.isEmpty, "nothing loads without a press")
    }

    /// The person had pressed Download before. Otherwise it would go on at the next start, without a press.
    @Test(arguments: [HearingFilesProblem.offline, .noSpace(needed: 1), .damaged, .other]) func laterAfterAFailureEndsTheWish(problem: HearingFilesProblem) throws {
        let (model, files) = model(.failed(problem, left: 1))
        model.leaveHearing()
        #expect(try #require(files).calls == ["pause"] && host.settings.finishedSetup)
    }

    @Test func theButtonStartsItAndLeavingThePageDoesNotStopIt() throws {
        let (model, files) = model(Self.missing)
        try #require(files).press(.load)
        model.goOn()
        model.closed()
        #expect(files?.calls == ["load"])
    }

    /// Either this Mac listens or the server does, whatever happens to the download.
    @Test(arguments: [nil, .impossible, .ready, missing, .loading(done: 1, of: 2), .failed(.offline, left: 1)] as [HearingFilesState?])
    func theFirstRequestCanBeSpokenIfTheMicrophoneIsOn(state: HearingFilesState?) {
        #expect(model(state).0.canSpeak)
        #expect(!model(state, microphone: .refused).0.canSpeak && !model(state, microphone: .notYet).0.canSpeak)
        host.heardHere = .notNow
        #expect(!model(state).0.canSpeak, "nobody would hear it")
        host.heardHere = .later
        host.settings.microphoneOn = false
        #expect(!model(state).0.canSpeak)
    }
}
