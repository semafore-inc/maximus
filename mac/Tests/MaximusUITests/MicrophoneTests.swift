import MaximusDemo
import MaximusKit
import MaximusRustCore
import Testing

@testable import MaximusUI

/// The microphone that is on without a press, and what a request cannot do without. Everything in it is made up.
@MainActor struct MicrophoneTests {
    @MainActor private final class Desk {
        let store: MemorySettings
        let permissions: FakePermissions
        let clock = ManualClock()
        var microphones: [FakeMicrophone] = []
        var links: [Link] = []
        var screens: [FakeScreen] = []
        var starts = 0
        /// What each session was made for.
        var ways: [HeardHere] = []
        private(set) var model: AppModel!

        final class Link: ServerLink {
            var onEvent: ((ServerEvent) -> Void)?
            var asked: [String] = []
            func connect() {}
            func disconnect() {}
            func send(track: String, payload: JSONValue) { if let text = payload["text"]?.string { asked.append(text) } }
            func send(_ frame: CapturedFrame) {}
            var samples = 0, needs: [Need] = []
            func send(samples: [Float]) { self.samples += samples.count }
            func need(_ need: Need) { needs.append(need) }
            func drop(_ why: Dropping) {}
        }

        init(
            refused: [Permission] = [], destination: Destination = .server(address: "maximus.example.com"), store: MemorySettings? = nil,
            finished: Bool = true, hearing: FakeHearingFiles? = nil
        ) {
            var settings = AppSettings()
            (settings.destination, settings.finishedSetup) = (destination, finished)
            self.store = store ?? MemorySettings(settings)
            permissions = FakePermissions(.all(but: refused))
            model = AppModel(store: self.store, permissions: permissions, clock: clock, canConnect: true, hearing: hearing, waitsForBar: false) { [unowned self] wish in
                ways.append(wish.heardHere)
                links.append(Link())
                microphones.append(FakeMicrophone())
                screens.append(FakeScreen())
                let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
                let session = Session(
                    core: RustCore(settings: wish.settings.core), screen: screens.last!, microphone: microphones.last!, targets: computer, input: computer,
                    link: links.last!, clock: clock, destination: "test", heardHere: wish.heardHere)
                return LiveComputer(session: session, tryOut: nil, start: { [unowned self] in starts += 1 }, end: {})
            }
        }
        func ready(voice: Bool = true) {
            links.last?.onEvent?(.link(.connected))
            links.last?.onEvent?(.connection(up: true))
            links.last?.onEvent?(.ready(["v": 1, "epoch": 1, "voice": .bool(voice)]))
        }
        func lose(_ state: LinkState) {
            links.last?.onEvent?(.connection(up: false))
            links.last?.onEvent?(.link(state))
        }
        var isOn: Bool { model.session.microphone == .on && microphones.last?.isOn == true }
    }

    // MARK: On by default

    @Test func itIsOnWithoutAPress() {
        let desk = Desk()
        #expect(!desk.isOn, "nobody hears it before there is a server")
        desk.ready()
        #expect(desk.isOn && desk.model.session.words.state == "Listening" && desk.model.needsStrip, "and the bar says so")
    }

    @Test func thePersonsOffIsRemembered() {
        let desk = Desk()
        desk.ready()
        desk.model.press(.mute)
        #expect(!desk.isOn && !desk.store.load().microphoneOn)
        let next = Desk(store: desk.store)
        next.ready()
        #expect(!next.isOn, "also when the app starts again")
        next.model.press(.talk)
        #expect(next.isOn && next.store.load().microphoneOn)
        let last = Desk(store: desk.store)
        last.ready()
        #expect(last.isOn)
    }

    /// Nobody has to restart the app for it, and nobody loses a task to it.
    @Test func theFinishedDownloadTurnsSoundIntoWordsOnceNothingIsGoingOn() async throws {
        let files = FakeHearingFiles(.missing(left: 1, of: 1))
        let desk = Desk(hearing: files)
        desk.ready()
        desk.model.session.submit("open the budget")
        #expect(desk.ways == [.later] && desk.model.session.isBusy)
        files.state = .ready
        for _ in 0..<20 { try await Task.sleep(for: .milliseconds(5)) }
        #expect(desk.ways == [.later] && desk.model.heardHere == .later, "Settings say what is true now")
        desk.model.session.stop()
        for _ in 0..<500 where desk.ways.count < 2 { try await Task.sleep(for: .milliseconds(10)) }
        #expect(desk.ways == [.later, .everything] && desk.model.heardHere == .everything)
    }

    // MARK: The download cannot be used any more

    private func until(_ way: HeardHere, _ desk: Desk) async throws {
        for _ in 0..<300 where desk.model.heardHere != way { try await Task.sleep(for: .milliseconds(10)) }
        #expect(desk.model.heardHere == way && (way == .notNow || desk.ways.last == way))
    }
    private func hearsNobody(_ desk: Desk) {
        desk.ready()
        desk.microphones.last?.onSamples?([Float](repeating: 0.2, count: 16_000))
        #expect(!desk.isOn && desk.links.last?.samples == 0 && desk.model.session.voiceWords == "No voice")
        #expect(desk.model.session.problem == HeardHere.notNow.cannotHear)
        desk.model.session.submit("open the budget")
        #expect(desk.links.last?.asked == ["open the budget"], "typing works")
    }

    /// They were told that the sound never leaves this Mac, so a server that can hear gets none of it.
    @Test(arguments: [.failed(.damaged, left: 1), .failed(.unreadable, left: 0), .missing(left: 1, of: 1), .loading(done: 0, of: 1)] as [HearingFilesState])
    func withoutTheFilesNobodyIsHeardAndNoSoundLeaves(state: HearingFilesState) async throws {
        let files = FakeHearingFiles(.ready)
        let desk = Desk(hearing: files)
        files.state = state
        try await until(.notNow, desk)
        #expect(desk.model.session.problem == HeardHere.notNow.cannotHear, "also before there is a connection")
        #expect(desk.ways == [.everything], "nothing has to begin again for it")
        hearsNobody(desk)
        // It is still so when the app starts again.
        let next = Desk(store: desk.store, hearing: FakeHearingFiles(state))
        #expect(next.ways == [.notNow])
        hearsNobody(next)
    }

    @Test func onceTheFilesAreBackTheMicrophoneComesBackByItself() async throws {
        let files = FakeHearingFiles(.ready)
        let desk = Desk(hearing: files)
        files.state = .failed(.damaged, left: 1)
        try await until(.notNow, desk)
        files.state = .ready
        try await until(.everything, desk)
        desk.ready()
        #expect(desk.isOn && desk.model.session.problem == nil)
    }

    @Test func onlyThePersonsChoiceSendsTheSoundAgain() async throws {
        let files = FakeHearingFiles(.ready)
        let desk = Desk(hearing: files)
        desk.model.sendSoundInstead()
        #expect(desk.store.load().soundStaysHere, "there is nothing to choose while it works")
        files.state = .failed(.damaged, left: 1)
        try await until(.notNow, desk)
        desk.model.sendSoundInstead()
        try await until(.later, desk)
        desk.ready()
        #expect(desk.isOn)
        #expect(Desk(store: desk.store, hearing: FakeHearingFiles(files.state)).ways == [.later], "it is remembered")
        files.state = .ready
        try await until(.everything, desk)
        files.state = .missing(left: 1, of: 1)
        try await until(.notNow, desk)
    }

    /// The bar must not say that Maximus listens when nobody does. But nobody loses a task to it.
    @Test func inTheMiddleOfATaskOnlyTheMicrophoneGoesOff() async throws {
        let files = FakeHearingFiles(.ready)
        let desk = Desk(hearing: files)
        desk.ready()
        desk.model.session.submit("open the budget")
        #expect(desk.isOn)
        files.state = .failed(.damaged, left: 1)
        try await until(.notNow, desk)
        #expect(!desk.isOn && desk.model.session.isBusy && desk.ways == [.everything])
        #expect(desk.model.session.problem == HeardHere.notNow.cannotHear)
        files.state = .ready
        for _ in 0..<20 { try await Task.sleep(for: .milliseconds(5)) }
        #expect(desk.model.heardHere == .notNow && !desk.isOn, "Settings say what is true now")
        desk.model.session.stop()
        try await until(.everything, desk)
        desk.ready()
        #expect(desk.isOn)
    }

    /// Muted, there is nothing to say about it.
    @Test func whoeverIsMutedIsToldNothing() async throws {
        let files = FakeHearingFiles(.ready)
        let desk = Desk(hearing: files)
        desk.model.chooseMicrophone(false)
        files.state = .failed(.damaged, left: 1)
        try await until(.notNow, desk)
        desk.ready()
        #expect(desk.model.session.problem == nil)
    }

    @Test func anotherServerListensToo() {
        let desk = Desk()
        desk.ready()
        desk.model.useServer(address: "other.example.com", token: "")
        #expect(desk.microphones.count == 2 && !desk.microphones[0].isOn)
        desk.ready()
        #expect(desk.isOn)
    }

    @Test func theSwitchInSettingsCountsAtOnce() {
        let desk = Desk()
        desk.ready()
        desk.model.chooseMicrophone(false)
        #expect(!desk.isOn && !desk.store.load().microphoneOn)
        desk.model.chooseMicrophone(true)
        #expect(desk.isOn)
    }

    @Test(arguments: [[Permission.microphone], [.screen]]) func withoutItsPermissionItStaysOffUntilItIsAllowed(_ refused: [Permission]) {
        let desk = Desk(refused: refused)
        desk.ready()
        #expect(!desk.isOn && desk.model.missing == nil && desk.model.session.problem == nil, "nobody asked for anything")
        desk.permissions.states = .all()
        desk.model.lookAtPermissions()
        #expect(desk.isOn)
        desk.permissions.states = .all(but: refused)
        desk.model.lookAtPermissions()
        #expect(!desk.isOn && desk.store.load().microphoneOn, "macOS took it back, not the person")
    }

    @Test func notBeforeSetupIsDone() {
        let desk = Desk(finished: false)
        desk.ready()
        #expect(!desk.isOn)
    }

    // MARK: While nobody hears it

    /// The microphone is closed then, but it would come back with the connection. Whoever wants it off has to be able to say so.
    @Test(arguments: [LinkState.tryingAgain(""), .refused(""), .waiting(.starting(minutes: 2)), .waiting(.busy)])
    func aPressWhileTheServerIsAwayTurnsItOffForGood(_ away: LinkState) {
        let desk = Desk()
        desk.ready()
        desk.lose(away)
        #expect(!desk.isOn && desk.microphones.last?.isOn == false)
        #expect(desk.model.session.voiceWords == "Mic on, waiting for the connection")
        desk.model.toggleMicrophone()
        #expect(desk.model.session.voiceWords == "Mic off" && !desk.store.load().microphoneOn)
        desk.ready()
        #expect(!desk.isOn, "it stays off when the server is back")
        #expect(desk.model.session.problem == nil)
    }

    /// From the beginning, or in the middle of a connection.
    private func loseHearing(_ how: String, _ desk: Desk) {
        desk.ready(voice: how != "ready")
        if how != "ready" { desk.links.last?.onEvent?(.voice(false)) }
        #expect(!desk.isOn && desk.model.session.voiceWords == "No voice")
    }
    private func hearAgain(_ how: String, _ desk: Desk) {
        if how == "ready" { desk.lose(.tryingAgain("")) }
        if how == "ready" { desk.ready() } else { desk.links.last?.onEvent?(.voice(true)) }
        #expect(desk.model.session.canHear)
    }

    /// Whoever wants it off must not find it on again as soon as the server can hear.
    @Test(arguments: ["ready", "voice"], ["the button above", "the button below", "the keys"])
    func whileTheServerDoesNotHearItCanBeTurnedOffForGood(how: String, press: String) {
        let desk = Desk()
        loseHearing(how, desk)
        let button = desk.model.session.words.buttons.first
        #expect(button == .mute, "the button above says what it does")
        switch press {
        case "the button above": desk.model.press(button ?? .talk)
        case "the button below": desk.model.toggleMicrophone()
        default: desk.model.switchVoiceAndTyping()
        }
        #expect(desk.model.session.voiceWords == "Mic off" && !desk.store.load().microphoneOn)
        #expect(desk.model.session.problem == nil && desk.model.session.words.buttons.first == .talk)
        hearAgain(how, desk)
        #expect(!desk.isOn && desk.microphones.last?.isOn == false, "it stays off")
        #expect(desk.model.session.voiceWords == "Mic off" && desk.model.session.problem == nil)
    }

    @Test(arguments: ["ready", "voice"]) func aSecondPressWhileTheServerDoesNotHearWantsItAgain(how: String) {
        let desk = Desk()
        loseHearing(how, desk)
        desk.model.toggleMicrophone()
        desk.model.toggleMicrophone()
        #expect(!desk.isOn && desk.model.session.voiceWords == "No voice" && desk.store.load().microphoneOn)
        #expect(desk.model.session.problem == desk.model.session.cannotHear, "and the bar says why nothing happens")
        hearAgain(how, desk)
        #expect(desk.isOn && desk.model.session.problem == nil)
    }

    /// Nothing is in use, so nobody asks the server. Without a press it comes back.
    @Test(arguments: ["ready", "voice"]) func whoeverDoesNothingIsHeardAgain(how: String) {
        let desk = Desk()
        loseHearing(how, desk)
        hearAgain(how, desk)
        #expect(desk.isOn)
    }

    @Test func aSecondPressWhileTheServerIsAwayTurnsItOnAgain() {
        let desk = Desk()
        desk.ready()
        desk.lose(.tryingAgain(""))
        desk.model.toggleMicrophone()
        desk.model.toggleMicrophone()
        #expect(desk.model.session.voiceWords == "Mic on, waiting for the connection" && desk.store.load().microphoneOn)
        #expect(desk.microphones.last?.isOn == false)
        desk.ready()
        #expect(desk.isOn)
    }

    // MARK: Talk after Mute

    @Test func talkAfterMuteConnectsWhileTheLinkRests() {
        let desk = Desk()
        desk.ready()
        desk.links[0].onEvent?(.link(.resting))
        desk.links[0].onEvent?(.connection(up: false))
        desk.model.press(.mute)
        desk.links[0].needs = []
        desk.model.press(.talk)
        #expect(desk.isOn && desk.links[0].needs.contains(.listening))
        desk.microphones[0].hear(FakeMicrophone.hum(16_000))
        #expect(desk.links[0].samples == 0)
        desk.ready()
        #expect(desk.links[0].samples == 16_000, "the whole sentence")
    }

    /// Whether somebody was in the middle of a sentence is only known for the time in which the microphone was on.
    @Test(arguments: [(5, false), (20, true)] as [(UInt64, Bool)]) func aSentenceThatWasCutLongAgoIsOver(_ seconds: UInt64, _ isNew: Bool) {
        let desk = Desk()
        desk.ready()
        desk.model.press(.mute)
        desk.model.press(.talk)
        desk.microphones[0].hear(FakeMicrophone.hum(3200))
        desk.model.press(.mute)
        desk.clock.advance(by: seconds * 1000)
        desk.model.press(.talk)
        desk.links[0].samples = 0
        desk.microphones[0].hear(FakeMicrophone.hum(3200))
        #expect((desk.links[0].samples > 0) == isNew, "the rest of a sentence can mean the opposite of the whole one")
    }

    // MARK: What is missing

    /// Maximus can explain and point without it, so the request goes out.
    @Test(arguments: [false, true]) func withoutAccessibilityTheBarSaysSo(_ wasAllowed: Bool) {
        let desk = Desk(refused: [.accessibility])
        desk.model.wasAllowed = { _ in wasAllowed }
        desk.ready()
        #expect(desk.model.missing == nil, "nobody asked for anything")
        desk.model.fieldText = "Open the garden page"
        desk.model.submitField()
        #expect(desk.links[0].asked == ["Open the garden page"] && desk.model.fieldText.isEmpty)
        #expect(desk.model.missing == .permission(.accessibility, wasAllowed: wasAllowed))
        let words = desk.model.missing?.words(for: "Maximus Try") ?? ""
        #expect(words.contains("cannot click and type") && !words.contains("nothing was sent"))
        #expect(words.contains("press the minus button") == wasAllowed)
        desk.model.clearMissing()
        desk.model.fieldText = "Open the next page"
        desk.model.submitField()
        #expect(desk.model.missing == nil, "whoever put it away knows it")
        desk.model.press(.talk)
        #expect(desk.model.missing == nil)
    }

    @Test func theNoteAboutAccessibilityGoesOnceItIsAllowed() {
        let desk = Desk(refused: [.accessibility])
        desk.ready()
        desk.model.press(.mute)
        desk.model.press(.talk)
        #expect(desk.isOn && desk.model.missing == .permission(.accessibility, wasAllowed: false))
        desk.permissions.states = .all(but: [.accessibility, .microphone])
        desk.model.lookAtPermissions()
        #expect(desk.model.missing == .permission(.accessibility, wasAllowed: false))
        desk.permissions.states = .all()
        desk.model.lookAtPermissions()
        #expect(desk.model.missing == nil)
    }

    /// What was typed at the beginning of a very long start is not sent, and not lost either.
    @Test func wordsThatBecameTooOldGoBackIntoTheField() {
        let desk = Desk()
        desk.links[0].onEvent?(.connection(up: false))
        desk.model.fieldText = "Open the garden page"
        desk.model.submitField()
        desk.links[0].onEvent?(.link(.waiting(.starting(minutes: 5))))
        desk.clock.advance(by: 300_000)
        desk.ready()
        #expect(desk.links[0].asked.isEmpty && desk.model.fieldText == "Open the garden page")
        desk.model.submitField()
        #expect(desk.links[0].asked == ["Open the garden page"] && desk.model.fieldText.isEmpty)
    }

    @Test func wordsThatAreBeingWrittenAreNotReplaced() {
        let desk = Desk()
        desk.links[0].onEvent?(.connection(up: false))
        desk.model.fieldText = "Open the garden page"
        desk.model.submitField()
        desk.model.fieldText = "And then"
        desk.links[0].onEvent?(.link(.waiting(.starting(minutes: 5))))
        desk.clock.advance(by: 300_000)
        desk.ready()
        #expect(desk.model.fieldText == "And then" && desk.model.session.unfinished == "Open the garden page")
    }

    @Test(arguments: [false, true]) func withoutTheScreenNothingIsSent(_ wasAllowed: Bool) {
        let desk = Desk(refused: [.screen])
        desk.model.wasAllowed = { _ in wasAllowed }
        desk.ready()
        desk.model.fieldText = "Open the garden page"
        desk.model.submitField()
        #expect(desk.links[0].asked.isEmpty && !desk.model.session.isBusy)
        #expect(desk.model.missing == .permission(.screen, wasAllowed: wasAllowed))
        #expect(desk.model.missing?.words(for: "Maximus Try").contains("select “Maximus Try” in the list, press the minus button") == wasAllowed)
        #expect(desk.model.fieldText == "Open the garden page", "it can be sent later")
        var opened: [Permission] = []
        desk.model.onOpenPermission = { opened.append($0) }
        desk.model.fixMissing()
        #expect(opened == [.screen])
        desk.permissions.states = .all()
        desk.model.lookAtPermissions()
        #expect(desk.model.missing == nil)
        desk.model.submitField()
        #expect(desk.links[0].asked == ["Open the garden page"] && desk.model.fieldText.isEmpty)
    }

    /// A pause is remembered, and whoever asks for something later may have forgotten it.
    @Test func aRequestDuringAPauseIsNotSentBlind() {
        let before = Desk()
        before.ready()
        before.model.pauseScreen(true)
        let desk = Desk(store: before.store)
        desk.ready()
        #expect(desk.model.session.isPaused && desk.model.missing == nil, "it stays, and nobody asked for anything")
        desk.model.fieldText = "Write a list"
        desk.model.submitField()
        #expect(desk.model.missing == .paused && desk.links[0].asked.isEmpty && desk.model.fieldText == "Write a list")
        desk.model.fixMissing()
        #expect(!desk.model.session.isPaused && !desk.store.load().screenPaused && desk.model.missing == nil)
        #expect(desk.links[0].asked == ["Write a list"] && desk.model.fieldText.isEmpty, "one press is enough")
    }

    @Test func theOtherContinueOnlyEndsThePause() {
        let desk = Desk()
        desk.ready()
        desk.model.pauseScreen(true)
        desk.model.fieldText = "Write a list"
        desk.model.submitField()
        desk.model.pauseScreen(false)
        #expect(desk.model.missing == nil && desk.links[0].asked.isEmpty && desk.model.fieldText == "Write a list")
    }

    @Test func withoutTheScreenTalkSaysItToo() {
        let desk = Desk(refused: [.screen])
        desk.ready()
        desk.model.press(.talk)
        #expect(!desk.isOn && desk.model.missing == .permission(.screen, wasAllowed: false))
    }

    /// Whoever used only the made-up window of an older version has no server.
    @Test func withoutAServerItIsSaidFromTheStart() {
        let desk = Desk(destination: .notChosen)
        #expect(desk.model.missing == .server)
        desk.model.clearMissing()
        desk.model.fieldText = "Open the garden page"
        desk.model.submitField()
        #expect(desk.model.missing == .server && desk.links[0].asked.isEmpty)
        var opened = 0
        desk.model.onOpenSettings = { opened += 1 }
        desk.model.fixMissing()
        #expect(opened == 1)
        desk.model.useServer(address: "maximus.example.com", token: "")
        #expect(desk.model.missing == nil)
    }

    @Test(arguments: ["stop", "Clear that", "Cancel."]) func whatIsDoneHereNeedsNothing(_ words: String) {
        let desk = Desk(refused: [.screen])
        desk.model.fieldText = words
        desk.model.submitField()
        #expect(desk.model.missing == nil && desk.model.fieldText.isEmpty)
    }

    /// Each try would make macOS ask again.
    @Test func theLiveViewWaitsForThePermission() {
        var settings = AppSettings()
        settings.destination = .server(address: "maximus.example.com")
        (settings.finishedSetup, settings.askedLiveScreen, settings.liveScreen) = (true, true, true)
        let desk = Desk(refused: [.screen], store: MemorySettings(settings))
        func ready() { desk.links[0].onEvent?(.ready(["v": 1, "epoch": 1, "live": true])) }
        desk.ready()
        ready()
        #expect(!desk.screens[0].isOn)
        desk.permissions.states = .all()
        desk.model.lookAtPermissions()
        #expect(desk.screens[0].isOn && desk.store.load().isLive)
    }

    /// What watches the person's own mouse hears nothing if it began without the permission.
    @Test func accessibilityThatIsAllowedLaterStartsTheWatcherAnew() {
        let desk = Desk(refused: [.accessibility])
        #expect(desk.starts == 1)
        desk.model.lookAtPermissions()
        #expect(desk.starts == 1)
        desk.permissions.states = .all()
        desk.model.lookAtPermissions()
        #expect(desk.starts == 2)
    }
}
