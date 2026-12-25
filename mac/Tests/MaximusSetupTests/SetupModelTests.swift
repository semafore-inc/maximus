import Foundation
import MaximusKit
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
            model.go(to: .welcome)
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

    @Test func itOpensWhereItWasLeft() {
        let first = model()
        first.go(to: .stop)
        #expect(model().step == .stop)
        first.go(to: .firstTask)
        first.goOn()
        #expect(model().step == .welcome, "after the end, it begins at the front again")
    }

    @Test func backStopsAtTheFirstPage() {
        let model = model()
        model.go(to: .screen)
        model.goBack()
        model.goBack()
        #expect(model.step == .welcome)
    }

    // MARK: When it looks

    @Test func aNewInstallationGetsTheLiveViewOnlyAfterThePageAndTheEnd() {
        let model = model()
        #expect(model.looksAlways && !host.settings.isLive)
        model.go(to: .view)
        #expect(!host.settings.askedLiveScreen, "seeing the page is no answer")
        model.goOn()
        #expect(model.step == .firstTask && host.settings.askedLiveScreen && !host.settings.isLive)
        model.goOn()
        #expect(host.settings.isLive)
        #expect(!self.model().hasQuestion)
    }

    @Test func whoeverSkipsThePageDoesNotGetIt() {
        let model = model()
        model.go(to: .view)
        model.go(to: .firstTask)
        model.goOn()
        #expect(host.settings.finishedSetup && !host.settings.isLive)
        let next = self.model()
        #expect(next.hasQuestion && !next.looksAlways, "it is asked for the next time")
    }

    @Test(arguments: [true, false]) func somebodyWhoUsesMaximusIsAskedOnce(_ isYes: Bool) {
        host.settings.finishedSetup = true
        let model = model()
        var finished = 0
        model.onFinish = { finished += 1 }
        #expect(model.hasQuestion && !model.looksAlways && !model.isUnfinished)
        model.askAboutView()
        #expect(model.step == .view && model.isQuestion && !host.settings.isLive)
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
        let model = model()
        if isLive { model.askAboutView() } else { model.go(to: .view) }
        #expect(model.looksAlways == !isLive)
        host.change { ($0.liveScreen, $0.askedLiveScreen) = (isLive, true) }
        model.look()
        #expect(model.looksAlways == isLive, "the page shows it")
        model.goOn()
        #expect(host.settings.liveScreen == isLive && host.settings.askedLiveScreen)
    }

    @Test func aChoiceMadeInSettingsJustBeforeContinueIsKept() {
        let model = model()
        model.go(to: .view)
        model.looksAlways = true
        host.change { ($0.liveScreen, $0.askedLiveScreen) = (false, true) }
        model.goOn()
        #expect(!host.settings.liveScreen && host.settings.askedLiveScreen && !model.looksAlways)
    }

    @Test func aTickAfterTheChoiceInSettingsCounts() {
        let model = model()
        model.go(to: .view)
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
        host.settings.useThisComputer = true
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

    @Test func aLossDoesNotMatterWhilePractising() {
        host.fakes.states[.screen] = .allowed
        model().look()
        host.fakes.states[.screen] = .notYet
        #expect(model().lost() == nil)
    }

    // MARK: Hidden apps

    /// From the first moment, so that somebody who closes setup early has them hidden too.
    @Test func passwordManagersAreHiddenAtOnceAndPrivateAppsOnlyOffered() {
        let model = model(apps: PretendApps(installed: ["com.bitwarden.desktop", "com.apple.MobileSMS"]))
        #expect(host.settings.hiddenApps == ["com.bitwarden.desktop"])
        #expect(model.apps.map(\.id) == ["com.bitwarden.desktop", "com.apple.MobileSMS"])
        #expect(model.apps.map(\.isHidden) == [true, false])
    }

    @Test func aTickCountsAtOnce() {
        let model = model(apps: PretendApps(installed: ["com.bitwarden.desktop", "com.apple.MobileSMS"]))
        model.go(to: .hiddenApps)
        model.hide("com.apple.MobileSMS", true)
        #expect(host.settings.hiddenApps == ["com.bitwarden.desktop", "com.apple.MobileSMS"])
        model.hide("com.bitwarden.desktop", false)
        #expect(host.settings.hiddenApps == ["com.apple.MobileSMS"])
    }

    /// Settings can change the same list while setup is open, or between two times.
    @Test func whatWasHiddenInSettingsStaysHidden() {
        host.settings.finishedSetup = true
        let model = model(apps: PretendApps(installed: ["com.apple.MobileSMS"]))
        host.settings.hiddenApps = ["com.apple.MobileSMS", "com.example.bank"]
        for step in SetupStep.allCases { model.go(to: step) }
        #expect(host.settings.hiddenApps == ["com.apple.MobileSMS", "com.example.bank"])
        model.go(to: .hiddenApps)
        #expect(model.apps.filter(\.isHidden).map(\.id) == ["com.apple.MobileSMS", "com.example.bank"])
    }

    @Test func afterSetupNothingIsHiddenBehindThePersonsBack() {
        host.settings.finishedSetup = true
        let model = model(apps: PretendApps(installed: ["com.bitwarden.desktop"]))
        #expect(host.settings.hiddenApps.isEmpty)
        model.go(to: .hiddenApps)
        #expect(host.settings.hiddenApps == ["com.bitwarden.desktop"] && model.apps.map(\.isHidden) == [true], "here it is seen")
    }

    @Test func whatThePersonDecidedStays() {
        host.settings.hiddenApps = ["com.example.bank"]
        let installed = PretendApps(installed: ["com.bitwarden.desktop"], names: ["com.example.bank": "Bank"])
        let first = model(apps: installed)
        #expect(first.apps.map(\.name).contains("Bank"))
        first.hide("com.bitwarden.desktop", false)
        first.go(to: .hiddenApps)
        first.goOn()
        #expect(host.settings.hiddenApps == ["com.example.bank"])
        #expect(model(apps: installed).apps.first { $0.id == "com.bitwarden.desktop" }?.isHidden == false, "not ticked again")
    }

    @Test func anotherAppCanBeAdded() {
        let model = model()
        model.add(FoundApp(id: "com.example.diary", name: "Diary"))
        model.add(FoundApp(id: "com.example.diary", name: "Diary"))
        model.go(to: .hiddenApps)
        model.goOn()
        #expect(host.settings.hiddenApps == ["com.example.diary"])
    }

    @Test func everySuggestionIsNamedOnce() {
        #expect(Set(SensitiveApps.all.map(\.id)).count == SensitiveApps.all.count)
        #expect(SensitiveApps.all.contains { $0.id == "com.apple.Passwords" && $0.kind == .passwords })
    }

    // MARK: Stop, and the first task

    @Test func stoppingInThePracticeWindowIsNoticed() {
        let model = model()
        model.go(to: .stop)
        model.tryStop()
        #expect(host.practiceWindow.plays == 1 && model.stopTry == .running)
        model.look()
        #expect(model.stopTry == .running)
        host.practiceWindow.stop()
        model.look()
        #expect(model.stopTry == .done)
    }

    @Test func aTaskThatEndedByItselfIsNotAStop() {
        let model = model()
        model.tryStop()
        host.practiceWindow.finish()
        model.look()
        #expect(model.stopTry == .missed)
        model.tryStop()
        #expect(model.stopTry == .running, "it can be tried again")
    }

    /// Each task of the practice window begins with a stop of the one before.
    @Test func startingSomethingElseIsNotAStop() {
        let model = model()
        model.go(to: .stop)
        model.tryStop()
        host.practiceWindow.stop()
        host.practiceWindow.isPlaying = true
        model.look()
        #expect(model.stopTry == .running)
    }

    @Test func anExerciseThatWasLeftIsNotTheFirstTask() {
        let leave: [(SetupModel) -> Void] = [{ $0.go(to: .firstTask) }, { $0.goBack() }, { $0.closed() }]
        for way in leave {
            let model = model()
            model.go(to: .stop)
            model.tryStop()
            way(model)
            #expect(!host.practiceWindow.isPlaying, "it is not left running")
            model.go(to: .firstTask)
            model.look()
            #expect(model.stopTry == .ready && model.firstTry == .ready)
        }
    }

    @Test func theFirstTaskCountsWhoeverStartsIt() {
        let model = model()
        model.go(to: .firstTask)
        #expect(model.firstTry == .ready)
        host.practiceWindow.isPlaying = true
        model.look()
        #expect(model.firstTry == .running)
        host.practiceWindow.finish()
        model.look()
        #expect(model.firstTry == .done)
    }

    @Test func setupWorksWhileThePracticeWindowIsOff() {
        host.hasPractice = false
        let model = model()
        model.go(to: .stop)
        model.tryStop()
        model.look()
        #expect(model.stopTry == .ready && !model.canPractise)
        model.goOn()
        #expect(model.step == .server)
    }

    // MARK: The server

    @Test func aServerWithAProblemKeepsThePageOpen() {
        let model = model()
        model.go(to: .server)
        model.choice = .mine
        model.address = "ws://not-safe.example"
        host.problem = "Without encryption, others could listen."
        model.goOn()
        #expect(model.step == .server && model.serverProblem == host.problem)
        host.problem = nil
        model.address = " maximus.example.com "
        model.token = "secret"
        model.goOn()
        #expect(model.step == .hiddenApps && host.saved?.address == "maximus.example.com" && host.saved?.token == "secret")
        #expect(model.token.isEmpty, "it is not kept here")
    }

    @Test func aServerChosenInSettingsStays() {
        let model = model()
        model.go(to: .server)
        host.settings.destination = .thisMac
        model.goOn()
        #expect(host.settings.destination == .thisMac, "changed while this page was open")
        model.goBack()
        #expect(model.choice == .mac)
    }

    /// Half an address is often one too, and the token would go there.
    @Test func onlyContinueUsesAServer() {
        let ways: [(SetupModel) -> Void] = [{ $0.go(to: .firstTask) }, { $0.goBack() }, { $0.closed() }, { $0.reopen() }]
        for way in ways {
            let model = model()
            model.go(to: .server)
            model.choice = .mine
            model.address = "other.exam"
            model.token = "secret"
            way(model)
            #expect(host.saved == nil && host.settings.destination == .notChosen)
        }
    }

    @Test func whatWasTypedIsStillThereWhileSetupIsOpen() {
        let model = model()
        model.go(to: .server)
        #expect(!model.hasServerEdits)
        model.choice = .mine
        model.address = "maximus.example.com"
        model.go(to: .firstTask)
        #expect(model.hasServerEdits, "the last page says that it does not count yet")
        model.go(to: .server)
        #expect(model.choice == .mine && model.address == "maximus.example.com")
        model.goOn()
        #expect(!model.hasServerEdits && host.settings.destination == .server(address: "maximus.example.com"))
        model.go(to: .server)
        model.token = "secret"
        model.closed()
        #expect(model.token.isEmpty && !model.hasServerEdits)
    }

    @Test func aServerChosenInSettingsShowsAtOnce() {
        let model = model()
        model.go(to: .server)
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
        model.go(to: .server)
        #expect(model.choice == .later)
        model.goOn()
        #expect(model.step == .hiddenApps && host.settings.destination == .notChosen)
    }

    @Test func theSavedServerIsShownAndLeftAlone() {
        host.settings.destination = .server(address: "maximus.example.com")
        let model = model()
        #expect(model.choice == .mine && model.address == "maximus.example.com")
        model.go(to: .server)
        model.goOn()
        #expect(host.saved == nil, "nothing changed, so nothing is saved or connected again")
        model.goBack()
        model.choice = .mac
        model.goOn()
        #expect(host.settings.destination == .thisMac)
    }

    @Test func anEmptyAddressIsAsked() {
        let model = model()
        model.go(to: .server)
        model.choice = .mine
        model.goOn()
        #expect(model.step == .server && model.serverProblem != nil)
    }

    // MARK: Updates

    @Test func lookingForUpdatesCanBeTurnedOffAndOnAgain() {
        let model = model()
        model.go(to: .data)
        #expect(model.looksForUpdates == true)
        model.lookForUpdates(false)
        #expect(model.looksForUpdates == false && host.looksForUpdates == false)
        model.lookForUpdates(true)
        #expect(model.looksForUpdates == true && host.looksForUpdates == true)
        host.looksForUpdates = nil
        model.go(to: .data)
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

    @Test func unreadableProgressStartsOver() throws {
        let name = "maximus-setup-test"
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let saved = SavedProgress(defaults)
        #expect(saved.load() == SetupProgress())
        defaults.set(Data("not json".utf8), forKey: "setup")
        #expect(saved.load() == SetupProgress())
        var progress = SetupProgress()
        progress.step = .server
        progress.asked = [.screen]
        saved.save(progress)
        #expect(saved.load() == progress)
    }
}
