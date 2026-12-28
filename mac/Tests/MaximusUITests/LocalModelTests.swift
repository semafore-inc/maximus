import Foundation
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusRustCore
import Testing

@testable import MaximusUI

/// The app's own server, as the app's model uses it. Nothing is started and no Keychain is touched.
@MainActor struct LocalModelTests {
    @MainActor final class Desk {
        let store = MemorySettings()
        let local: PretendLocal
        private(set) var wishes: [LiveWish] = []
        private(set) var model: AppModel!

        init(keys: Set<String> = [], destination: Destination = .notChosen, canConnect: Bool = true) {
            local = PretendLocal(keys: keys)
            var saved = AppSettings()
            (saved.destination, saved.finishedSetup) = (destination, true)
            store.save(saved)
            let clock = ManualClock()
            model = AppModel(store: store, permissions: FakePermissions(.all()), clock: clock, canConnect: canConnect, local: local, waitsForBar: false) {
                [unowned self] wish in
                wishes.append(wish)
                let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
                return LiveComputer(
                    session: Session(
                        core: RustCore(), screen: FakeScreen(), microphone: FakeMicrophone(), targets: computer, input: computer,
                        link: Snapshots.NoLink(), clock: clock, destination: "test"),
                    tryOut: nil, start: {}, end: {})
            }
        }

        func draft(_ change: (inout ModelDraft) -> Void) -> ModelDraft {
            var draft = ModelDraft(model.settings.model)
            change(&draft)
            return draft
        }
    }

    @Test func nothingRunsBeforeThisMacIsChosen() {
        let desk = Desk()
        #expect(desk.local.wishes == [nil] && !desk.model.usesServer)
        desk.model.choose(.thisMac)
        #expect(desk.local.wishes.last == LocalWish(model: .usual, usdPerDay: 5))
        #expect(desk.wishes.last?.hosted?.isOnThisMac == true && desk.wishes.last?.server == nil)
        #expect(desk.model.serverName == "this Mac")
        desk.model.choose(.notChosen)
        #expect(desk.local.wishes.last == .some(nil))
    }

    @Test func itStartsWithTheApp() {
        let desk = Desk(keys: ["openrouter"], destination: .thisMac)
        #expect(desk.local.wishes == [LocalWish(model: .usual, usdPerDay: 5)])
        desk.model.quit()
        #expect(desk.local.state == .off)
    }

    @Test func withoutTheConnectionNothingIsStarted() {
        let desk = Desk(keys: ["openrouter"], destination: .thisMac, canConnect: false)
        #expect(desk.local.wishes == [nil] && !desk.model.usesServer)
    }

    @Test func aRequestWithoutAKeySaysWhatIsMissing() {
        let desk = Desk(destination: .thisMac)
        desk.model.fieldText = "Hello"
        desk.model.submitField()
        #expect(desk.model.missing == .key && desk.model.fieldText == "Hello")
        #expect(desk.model.use(desk.draft { $0.key = "made-up" }) == nil)
        #expect(desk.model.missing == nil)
    }

    @Test func aKeyIsSavedAndUsedAtOnce() {
        let desk = Desk()
        #expect(desk.model.use(desk.draft { _ in }) == ModelDraft.noKey)
        #expect(desk.model.settings.destination == .notChosen && desk.local.saved.isEmpty)
        #expect(desk.model.use(desk.draft { $0.key = "made-up" }) == nil)
        #expect(desk.model.settings.destination == .thisMac && desk.local.state == .running)
        #expect(desk.wishes.count == 2)
        #expect(desk.model.use(desk.draft { _ in }) == nil)
        #expect(desk.wishes.count == 2, "nothing changed, so nothing starts anew")
    }

    @Test func anotherModelIsAnotherStart() {
        let desk = Desk(keys: ["openrouter"], destination: .thisMac)
        #expect(desk.model.use(desk.draft { $0.hosted = "inkling-2-small" }) == nil)
        #expect(desk.local.wishes.last??.model == .hosted("inkling-2-small") && desk.wishes.count == 2)
        #expect(desk.store.load().model == .hosted("inkling-2-small"))
        desk.model.limit(usdPerDay: 2)
        #expect(desk.local.wishes.last??.usdPerDay == 2 && desk.wishes.count == 3)
    }

    @Test func anOwnModelNeedsNoKey() {
        let desk = Desk()
        #expect(desk.model.use(desk.draft { ($0.isOwn, $0.own) = (true, OwnModel(address: "http://127.0.0.1:8000/v1/", name: "mine")) }) == nil)
        #expect(desk.model.settings.model == .own(OwnModel(address: "http://127.0.0.1:8000/v1", name: "mine")))
        #expect(desk.local.state == .running)
    }

    @Test func aMistakeChangesNothing() {
        let desk = Desk(keys: ["openrouter"], destination: .thisMac)
        #expect(desk.model.use(desk.draft { $0.isOwn = true }) == OwnModel.Problem.noAddress.words)
        struct Locked: LocalizedError { var errorDescription: String? { "The Keychain said no" } }
        desk.local.refusal = Locked()
        #expect(desk.model.use(desk.draft { $0.key = "made-up" }) == "The Keychain said no")
        #expect(desk.model.settings.model == .usual && desk.wishes.count == 1)
    }

    /// What was wrong can be put right somewhere else, such as an account without credit.
    @Test func tryingAgainStartsAServerThatHasFailed() {
        let desk = Desk(keys: ["openrouter"], destination: .thisMac)
        desk.local.state = .failed("no credit")
        desk.model.press(.retry)
        #expect(desk.local.wishes.count == 2 && desk.local.state == .running)
        desk.model.press(.retry)
        #expect(desk.local.wishes.count == 2)
    }

    @Test func aForgottenKeyIsMissing() {
        let desk = Desk(keys: ["openrouter"], destination: .thisMac)
        #expect(desk.model.forgetKey(for: .usual) == nil)
        #expect(desk.local.state == .needsKey)
    }
}
