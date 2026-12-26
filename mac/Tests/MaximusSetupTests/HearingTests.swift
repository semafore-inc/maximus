import MaximusKit
import Testing

@testable import MaximusSetup

/// The download that speech needs, at the page about the microphone. Nothing here loads anything.
@MainActor @Suite struct HearingTests {
    static let missing = HearingFilesState.missing(left: 707_000_000, of: 707_000_000)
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
        #expect(model.step == .data)
        for _ in SetupStep.allCases { model.goOn() }
        #expect(try #require(files).calls.isEmpty, "nothing loads without a press")
    }

    @Test func theButtonStartsItAndLeavingThePageDoesNotStopIt() throws {
        let (model, files) = model(Self.missing)
        try #require(files).press(.load)
        model.goOn()
        model.closed()
        #expect(files?.calls == ["load"])
    }

    /// The last page tells people to speak only if somebody would hear them.
    @Test func theFirstRequestIsTypedUntilItIsThere() {
        for (state, speaks) in [(nil, true), (.impossible, true), (.ready, true), (Self.missing, false), (.loading(done: 1, of: 2), false), (.checking, false)] as [(HearingFilesState?, Bool)] {
            #expect(model(state).0.canSpeak == speaks, "\(String(describing: state))")
        }
        host.settings.microphoneOn = false
        #expect(!model(.ready).0.canSpeak)
        host.settings.microphoneOn = true
        #expect(!model(.ready, microphone: .notYet).0.canSpeak)
    }
}
