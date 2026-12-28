import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import Testing

@testable import MaximusSetup

/// Everything here is made up: no question from macOS, no real app and no window.
@MainActor @Suite struct SetupModelTests {
    let host = PretendHost()
    let store = MemoryProgress()

    private func model(place: InstallPlace = .installed, apps: PretendApps = PretendApps()) -> SetupModel {
        SetupModel(host: host, store: store, apps: apps, place: place)
    }

    // MARK: Finding the way

    @Test func everyPageLeadsToTheNextWhateverWasAllowed() {
        for state in [PermissionState.allowed, .notYet, .refused] {
            host.fakes.states = Dictionary(uniqueKeysWithValues: Permission.allCases.map { ($0, state) })
            let model = model()
            model.go(to: .connect)
            for step in SetupStep.allCases.dropFirst() {
                model.goOn()
                #expect(model.step == step)
            }
            #expect(!host.settings.finishedSetup)
            model.goOn()
            #expect(host.settings.finishedSetup, "the last page ends it")
            host.settings.finishedSetup = false
        }
    }

    @Test func setupHasFourSteps() {
        #expect(SetupStep.allCases == [.connect, .screen, .accessibility, .microphone])
        #expect(SetupStep.allCases.map(\.name) == ["Connect", "Screen", "Control", "Voice"])
    }

    @Test func itOpensWhereItWasLeft() {
        let first = model()
        first.go(to: .accessibility)
        #expect(model().step == .accessibility)
        first.go(to: .microphone)
        first.goOn()
        #expect(model().step == .connect, "after the end, it begins at the front again")
    }

    @Test func backStopsAtTheFirstPage() {
        let model = model()
        model.go(to: .screen)
        model.goBack()
        model.goBack()
        #expect(model.step == .connect)
    }

    // MARK: When it looks

    @Test func aNewInstallationGetsTheLiveViewOnlyAfterThePageAndTheEnd() {
        host.fakes.states[.screen] = .allowed
        let model = model()
        #expect(model.looksAlways && !host.settings.isLive)
        model.go(to: .screen)
        #expect(model.showsViewChoice && !host.settings.askedLiveScreen, "seeing the page is no answer")
        model.goOn()
        #expect(model.step == .accessibility && host.settings.askedLiveScreen && !host.settings.isLive)
        model.goOn()
        model.goOn()
        #expect(host.settings.isLive)
        #expect(!self.model().hasQuestion)
    }

    @Test func whoeverSkipsThePageDoesNotGetIt() {
        host.fakes.states[.screen] = .allowed
        let model = model()
        model.go(to: .screen)
        model.go(to: .microphone)
        model.goOn()
        #expect(host.settings.finishedSetup && !host.settings.isLive)
        let next = self.model()
        #expect(next.hasQuestion && !next.looksAlways, "it is asked for the next time")
    }

    /// The choice is not on the page then, so going on is no answer to it.
    @Test(arguments: [PermissionState.notYet, .refused]) func withoutThePermissionNothingAboutTheViewIsSaved(_ state: PermissionState) {
        host.fakes.states[.screen] = state
        let model = model()
        model.go(to: .screen)
        #expect(!model.showsViewChoice)
        model.goOn()
        model.goOn()
        model.goOn()
        #expect(host.settings.finishedSetup && !host.settings.askedLiveScreen && !host.settings.isLive)
        #expect(self.model().hasQuestion)
    }

    @Test(arguments: [true, false]) func somebodyWhoUsesMaximusIsAskedOnce(_ isYes: Bool) {
        host.settings.finishedSetup = true
        let model = model()
        var finished = 0
        model.onFinish = { finished += 1 }
        #expect(model.hasQuestion && !model.looksAlways && !model.isUnfinished)
        model.askAboutView()
        #expect(model.isQuestion && !host.settings.isLive)
        #expect(!self.model().isUnfinished, "setup itself does not begin again")
        model.looksAlways = isYes
        model.goOn()
        #expect(finished == 1 && host.settings.isLive == isYes && host.finishes == 0)
        model.closed()
        #expect(host.settings.isLive == isYes && !self.model().hasQuestion && self.model().looksAlways == isYes)
    }

    @Test func closingTheQuestionChangesNothingAndCountsAsAsked() {
        host.settings.finishedSetup = true
        let model = model()
        model.askAboutView()
        model.looksAlways = true
        model.closed()
        #expect(!host.settings.isLive && !self.model().hasQuestion)
        self.model().askAboutView()
        #expect(!self.model().isQuestion)
    }

    /// Settings can be open next to it. What the person said last counts.
    @Test(arguments: [true, false]) func aChoiceMadeInSettingsMeanwhileIsKept(_ isLive: Bool) {
        host.settings.finishedSetup = isLive
        host.fakes.states[.screen] = .allowed
        let model = model()
        if isLive { model.askAboutView() } else { model.go(to: .screen) }
        #expect(model.looksAlways == !isLive)
        host.change { ($0.liveScreen, $0.askedLiveScreen) = (isLive, true) }
        model.look()
        #expect(model.looksAlways == isLive, "the page shows it")
        model.goOn()
        #expect(host.settings.liveScreen == isLive && host.settings.askedLiveScreen)
    }

    @Test func aChoiceMadeInSettingsJustBeforeContinueIsKept() {
        host.fakes.states[.screen] = .allowed
        let model = model()
        model.go(to: .screen)
        model.looksAlways = true
        host.change { ($0.liveScreen, $0.askedLiveScreen) = (false, true) }
        model.goOn()
        #expect(!host.settings.liveScreen && host.settings.askedLiveScreen && !model.looksAlways)
    }

    @Test func aTickAfterTheChoiceInSettingsCounts() {
        host.fakes.states[.screen] = .allowed
        let model = model()
        model.go(to: .screen)
        host.change { ($0.liveScreen, $0.askedLiveScreen) = (false, true) }
        model.look()
        model.looksAlways = true
        model.look()
        model.goOn()
        #expect(host.settings.liveScreen)
    }

    // MARK: Permissions

    @Test func lookingNeverAsks() {
        let model = model()
        for step in SetupStep.allCases {
            model.go(to: step)
            model.look()
        }
        #expect(host.fakes.asked.isEmpty)
        model.go(to: .screen)
        model.ask(.screen)
        #expect(host.fakes.asked == [.screen])
    }

    /// After the minus button the app is in no list until it asks. Setup remembers that it asked, and even that it was allowed.
    @Test(arguments: [Permission.screen, .accessibility], [false, true]) func theButtonAlwaysAsksMacOSFirst(_ permission: Permission, wasAllowed: Bool) {
        if wasAllowed {
            host.fakes.states[permission] = .allowed
            model().look()
            host.fakes.states[permission] = .notYet
        }
        let model = model()
        for _ in 0..<3 { model.ask(permission) }
        let once = ["ask \(permission)", "open \(permission)"]
        #expect(host.fakes.calls == once + once + once)
        #expect(model.advice(for: permission) == (wasAllowed ? .takenBack : permission == .screen ? .turnOnAndReopen : .turnOn))
    }

    @Test func theMicrophoneOnlyOpensAListThatHasTheApp() {
        let model = model()
        model.ask(.microphone)
        #expect(host.fakes.calls == ["ask microphone"], "the question of macOS is enough")
        host.fakes.states[.microphone] = .refused
        model.ask(.microphone)
        #expect(host.fakes.calls.suffix(2) == ["ask microphone", "open microphone"])
    }

    /// The name in the list, and the minus button only for a switch that is on already.
    @Test func theHelpNamesTheAppAsMacOSDoes() {
        for permission in [Permission.screen, .accessibility] {
            let words = permission.renewal(for: "Maximus Two")
            #expect(words.hasPrefix("Turn on the switch next to “Maximus Two”"))
            #expect(words.contains("Is it on already? Then it belongs to an older copy") && words.contains("minus button"))
        }
        #expect(!Permission.microphone.renewal(for: "Maximus").contains("minus"))
    }

    @Test func aPermissionGivenInSystemSettingsIsNoticed() {
        let model = model()
        var noticed: [Permission] = []
        model.onAllowed = { noticed.append($0) }
        model.go(to: .accessibility)
        model.look()
        #expect(model.advice(for: .accessibility) == .ask)
        model.ask(.accessibility)
        #expect(model.advice(for: .accessibility) == .turnOn)
        host.fakes.states[.accessibility] = .allowed
        model.look()
        model.look()
        #expect(model.advice(for: .accessibility) == .allowed && noticed == [.accessibility], "told once")
    }

    /// Its list in System Settings only names apps that got an answer, so there is nothing to turn on there.
    @Test func aMicrophoneWithoutAnAnswerCanBeAskedAgain() {
        let first = model()
        first.ask(.microphone)
        #expect(first.advice(for: .microphone) == .ask)
        host.fakes.states[.microphone] = .allowed
        first.look()
        host.fakes.states[.microphone] = .notYet
        #expect(model().advice(for: .microphone) == .ask, "also after macOS forgot it")
    }

    @Test func aRefusedMicrophoneLeadsToSystemSettings() {
        host.fakes.states[.microphone] = .refused
        #expect(model().advice(for: .microphone) == .refused)
    }

    /// macOS tells a running app about Screen Recording only after it was opened again.
    @Test func screenRecordingOffersToReopenAndComesBackToTheSamePage() {
        let model = model()
        var reopened = 0
        model.onReopen = { reopened += 1 }
        model.go(to: .screen)
        model.ask(.screen)
        #expect(model.advice(for: .screen) == .turnOnAndReopen)
        model.reopen()
        #expect(reopened == 1)

        let after = self.model()
        #expect(after.step == .screen)
        #expect(after.advice(for: .screen) == .turnOnAndReopen, "still off after opening again")
        host.fakes.states[.screen] = .allowed
        after.look()
        #expect(after.advice(for: .screen) == .allowed)
    }

    @Test func aPermissionThatWasTakenBackIsSaidOnce() {
        host.settings.finishedSetup = true
        host.fakes.states = [.screen: .allowed, .accessibility: .allowed]
        #expect(model().lost() == nil)
        host.fakes.states[.accessibility] = .notYet
        let next = model()
        #expect(next.lost() == .accessibility)
        next.go(to: .accessibility)
        #expect(next.advice(for: .accessibility) == .takenBack)
        #expect(model().lost() == nil, "the person knows by now")
        host.fakes.states[.accessibility] = .allowed
        #expect(model().lost() == nil)
        host.fakes.states[.accessibility] = .notYet
        #expect(model().lost() == .accessibility, "a new loss is said again")
    }

    // MARK: Hidden apps

    /// From the first moment, so that somebody who closes setup early has them hidden too.
    @Test func passwordManagersAreHiddenAtOnceAndPrivateAppsOnlyOffered() {
        let model = model(apps: PretendApps(installed: ["com.bitwarden.desktop", "com.apple.MobileSMS"]))
        #expect(host.settings.hiddenApps == ["com.bitwarden.desktop"])
        #expect(model.apps.map(\.id) == ["com.bitwarden.desktop", "com.apple.MobileSMS"])
        #expect(model.apps.map(\.isHidden) == [true, false])
    }

    /// Settings can change the same list while setup is open, or between two times.
    @Test func whatWasHiddenInSettingsStaysHidden() {
        host.settings.finishedSetup = true
        let model = model(apps: PretendApps(installed: ["com.apple.MobileSMS"]))
        host.settings.hiddenApps = ["com.apple.MobileSMS", "com.example.bank"]
        for step in SetupStep.allCases { model.go(to: step) }
        #expect(host.settings.hiddenApps == ["com.apple.MobileSMS", "com.example.bank"])
        model.go(to: .screen)
        #expect(model.apps.filter(\.isHidden).map(\.id) == ["com.apple.MobileSMS", "com.example.bank"])
    }

    @Test func afterSetupNothingIsHiddenBehindThePersonsBack() {
        host.settings.finishedSetup = true
        let model = model(apps: PretendApps(installed: ["com.bitwarden.desktop"]))
        #expect(host.settings.hiddenApps.isEmpty)
        model.go(to: .screen)
        #expect(host.settings.hiddenApps.isEmpty && model.hiddenNames.isEmpty, "the list is in Settings now")
    }

    @Test func whatThePersonDecidedStays() {
        let installed = PretendApps(installed: ["com.bitwarden.desktop"])
        _ = model(apps: installed)
        // In Settings.
        host.settings.hiddenApps = []
        let next = model(apps: installed)
        next.go(to: .screen)
        #expect(host.settings.hiddenApps.isEmpty && next.hiddenNames.isEmpty, "not hidden again")
    }

    /// The list itself is in Settings. The page only says what is hidden already.
    @Test func thePageAboutTheScreenNamesWhatIsHidden() {
        host.settings.hiddenApps = ["com.example.bank"]
        let model = model(apps: PretendApps(installed: ["com.bitwarden.desktop", "com.apple.MobileSMS"], names: ["com.example.bank": "Bank", "com.bitwarden.desktop": "Bitwarden"]))
        model.go(to: .screen)
        #expect(model.hiddenNames == ["Bitwarden", "Bank"])
    }

    @Test func everySuggestionIsNamedOnce() {
        #expect(Set(SensitiveApps.all.map(\.id)).count == SensitiveApps.all.count)
        #expect(SensitiveApps.all.contains { $0.id == "com.apple.Passwords" && $0.kind == .passwords })
    }

    // MARK: The server

    @Test func aServerWithAProblemKeepsThePageOpen() {
        let model = model()
        model.go(to: .connect)
        model.choice = .mine
        model.address = "ws://not-safe.example"
        host.problem = "Without encryption, others could listen."
        model.goOn()
        #expect(model.step == .connect && model.serverProblem == host.problem)
        host.problem = nil
        model.address = " maximus.example.com "
        model.token = "secret"
        model.goOn()
        #expect(model.step == .screen && host.saved?.address == "maximus.example.com" && host.saved?.token == "secret")
        #expect(model.token.isEmpty, "it is not kept here")
    }

    /// The committed configuration has no hosted address. A sign-in could not work then.
    @Test func withoutAHostedAddressOnlySelfHostingIsOffered() {
        #expect(model().serverChoices == [.mac, .mine, .later])
        host.settings.destination = .semafore
        #expect(model().choice == .later, "a saved choice that this copy cannot keep counts as none")
        host.account = .pretend()
        #expect(model().serverChoices == [.semafore, .mac, .mine, .later])
    }

    // MARK: The server in this app

    @Test func theServerInThisAppIsShownFirstAndCountsOnlyAfterContinue() {
        host.pretendLocal = PretendLocal()
        let model = model()
        #expect(model.choice == .mac && model.hasServerEdits && host.settings.destination == .notChosen)
        host.problem = ModelDraft.noKey
        model.goOn()
        #expect(model.step == .connect && model.serverProblem == ModelDraft.noKey)
        host.problem = nil
        model.draft.key = "made-up"
        model.goOn()
        #expect(model.step == .screen && host.used.last?.key == "made-up" && host.settings.destination == .thisMac)
        #expect(model.draft.key.isEmpty && !model.hasServerEdits, "it is not kept here")
    }

    @Test func anotherModelCountsAfterContinue() {
        host.pretendLocal = PretendLocal(keys: ["openrouter"])
        host.settings.destination = .thisMac
        let model = model()
        model.go(to: .connect)
        model.goOn()
        #expect(host.used.isEmpty, "nothing changed, so nothing starts anew")
        model.goBack()
        model.draft.hosted = "inkling-2-small"
        #expect(model.hasServerEdits)
        model.goOn()
        #expect(host.settings.model == .hosted("inkling-2-small"))
    }

    @Test func whoeverDecidedLaterIsNotAskedAgain() {
        host.pretendLocal = PretendLocal()
        host.settings.finishedSetup = true
        #expect(model().choice == .later)
    }

    @Test func itIsNotSuggestedToACopyThatCannotConnect() {
        host.pretendLocal = PretendLocal()
        host.canConnect = false
        #expect(model().choice == .later)
    }

    @Test func theModelIsNamedBeforeAnythingIsSent() {
        host.pretendLocal = PretendLocal()
        let model = model()
        #expect(model.dataWords.onwardTitle == "The model runs at OpenRouter")
        #expect(model.alwaysWords.contains("OpenRouter"))
        (model.draft.isOwn, model.draft.own.address) = (true, "http://127.0.0.1:8000/v1")
        #expect(model.dataWords.onwardTitle == "The model runs on this Mac")
        model.draft.own.address = "https://box.example/v1"
        #expect(model.dataWords.onwardTitle == "The model runs at box.example")
        model.choice = .mine
        #expect(model.dataWords.onwardTitle == "From there, it depends on the server")
    }

    /// Nothing is sent before the person chose a server and pressed Continue.
    @Test func noServerIsChosenForThePerson() {
        host.account = .pretend()
        let model = model()
        #expect(model.choice == .later)
        for _ in SetupStep.allCases { model.goOn() }
        #expect(host.settings.destination == .notChosen && host.settings.finishedSetup)
    }

    @Test func aServerChosenInSettingsStays() {
        let model = model()
        model.go(to: .connect)
        host.settings.destination = .thisMac
        model.goOn()
        #expect(host.settings.destination == .thisMac, "changed while this page was open")
        model.goBack()
        #expect(model.choice == .mac)
    }

    /// Half an address is often one too, and the token would go there.
    @Test func onlyContinueUsesAServer() {
        let ways: [(SetupModel) -> Void] = [{ $0.go(to: .microphone) }, { $0.goBack() }, { $0.closed() }, { $0.reopen() }]
        for way in ways {
            let model = model()
            model.go(to: .connect)
            model.choice = .mine
            model.address = "other.exam"
            model.token = "secret"
            way(model)
            #expect(host.saved == nil && host.settings.destination == .notChosen)
        }
    }

    @Test func whatWasTypedIsStillThereWhileSetupIsOpen() {
        let model = model()
        model.go(to: .connect)
        #expect(!model.hasServerEdits)
        model.choice = .mine
        model.address = "maximus.example.com"
        model.go(to: .microphone)
        #expect(model.hasServerEdits, "the last page says that it does not count yet")
        model.go(to: .connect)
        #expect(model.choice == .mine && model.address == "maximus.example.com")
        model.goOn()
        #expect(!model.hasServerEdits && host.settings.destination == .server(address: "maximus.example.com"))
        model.go(to: .connect)
        model.token = "secret"
        model.closed()
        #expect(model.token.isEmpty && !model.hasServerEdits)
    }

    @Test func aServerChosenInSettingsShowsAtOnce() {
        let model = model()
        model.go(to: .connect)
        host.settings.destination = .thisMac
        model.look()
        #expect(model.choice == .mac && !model.hasServerEdits)
        model.choice = .mine
        host.settings.destination = .notChosen
        model.look()
        #expect(model.choice == .mine, "but not over what is being typed")
    }

    @Test func decidingLaterIsAnAnswer() {
        let model = model()
        model.go(to: .connect)
        #expect(model.choice == .later)
        model.goOn()
        #expect(model.step == .screen && host.settings.destination == .notChosen)
    }

    @Test func theSavedServerIsShownAndLeftAlone() {
        host.settings.destination = .server(address: "maximus.example.com")
        let model = model()
        #expect(model.choice == .mine && model.address == "maximus.example.com")
        model.go(to: .connect)
        model.goOn()
        #expect(host.saved == nil, "nothing changed, so nothing is saved or connected again")
        model.goBack()
        model.choice = .mac
        model.goOn()
        #expect(host.settings.destination == .thisMac)
    }

    @Test func anEmptyAddressIsAsked() {
        let model = model()
        model.go(to: .connect)
        model.choice = .mine
        model.goOn()
        #expect(model.step == .connect && model.serverProblem != nil)
    }

    // MARK: Stopping and the first step

    @Test func stoppingIsNamedBeforeAnythingIsShown() {
        #expect(StopWords.points.map(\.title) == ["Press Stop in the bar", "Press Escape twice, quickly", "Just use your mouse or keyboard"])
        host.fakes.states[.accessibility] = .allowed
        let model = model()
        model.go(to: .accessibility)
        #expect(!model.hasShownClick, "nothing is shown without a press")
        model.showClick()
        #expect(model.hasShownClick)
        model.go(to: .accessibility)
        #expect(!model.hasShownClick, "the next time it begins again")
    }

    // MARK: Updates

    @Test func lookingForUpdatesCanBeTurnedOffAndOnAgain() {
        let model = model()
        model.go(to: .connect)
        #expect(model.looksForUpdates == true)
        model.lookForUpdates(false)
        #expect(model.looksForUpdates == false && host.looksForUpdates == false)
        model.lookForUpdates(true)
        #expect(model.looksForUpdates == true && host.looksForUpdates == true)
        host.looksForUpdates = nil
        model.go(to: .connect)
        #expect(model.looksForUpdates == nil)
    }

    // MARK: Where the app is

    @Test func aCopyInsideTheDownloadIsNoticed() {
        #expect(InstallPlace(path: "/Applications/Maximus.app", isReadOnly: false) == .installed)
        #expect(InstallPlace(path: "/Volumes/Maximus/Maximus.app", isReadOnly: true) == .download)
        #expect(InstallPlace(path: "/private/var/folders/x/T/AppTranslocation/1/d/Maximus.app", isReadOnly: true) == .download)
        #expect(InstallPlace(path: "/Volumes/Work/Maximus.app", isReadOnly: false) == .installed)
        #expect(model(place: .download).mustMove)
    }

    // MARK: What is remembered

    /// Somebody who was in the middle of the longer setup that there was before.
    @Test(arguments: [
        ("welcome", SetupStep.connect), ("screen", .screen), ("accessibility", .accessibility), ("microphone", .connect), ("data", .connect),
        ("stop", .connect), ("server", .connect), ("hiddenApps", .screen), ("view", .screen), ("firstTask", .microphone), ("connect", .connect),
        ("something newer", .connect),
    ]) func anOlderPageLeadsToAStepOfToday(_ saved: String, _ step: SetupStep) throws {
        let name = "maximus-setup-test-\(saved.hashValue)"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let old = #"{"step":"\#(saved)","asked":["screen"],"allowed":["screen","microphone"],"told":["microphone"],"offered":["com.apple.Passwords"]}"#
        defaults.set(Data(old.utf8), forKey: "setup")
        let progress = SavedProgress(defaults).load()
        #expect(progress.step == step)
        #expect(progress.asked == [.screen] && progress.allowed == [.screen, .microphone] && progress.told == [.microphone], "the rest is kept")
        #expect(progress.offered == ["com.apple.Passwords"])
        let model = SetupModel(host: host, store: SavedProgress(defaults), apps: PretendApps(installed: ["com.apple.Passwords"]), place: .installed)
        #expect(model.step == step && model.isUnfinished && host.settings.hiddenApps.isEmpty)
        #expect(model.advice(for: .screen) == .takenBack, "what was allowed before is still known")
    }

    @Test func progressWithoutAPageStaysWithoutOne() throws {
        let name = "maximus-setup-test-closed"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        defaults.set(Data(#"{"asked":[],"allowed":["screen"],"told":[],"offered":[]}"#.utf8), forKey: "setup")
        #expect(SavedProgress(defaults).load().step == nil && SavedProgress(defaults).load().allowed == [.screen])
    }

    @Test func unreadableProgressStartsOver() throws {
        let name = "maximus-setup-test"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let saved = SavedProgress(defaults)
        #expect(saved.load() == SetupProgress())
        defaults.set(Data("not json".utf8), forKey: "setup")
        #expect(saved.load() == SetupProgress())
        var progress = SetupProgress()
        progress.step = .connect
        progress.asked = [.screen]
        saved.save(progress)
        #expect(saved.load() == progress)
    }
}
