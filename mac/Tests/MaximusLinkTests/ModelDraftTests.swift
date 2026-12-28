import MaximusKit
import Testing

@testable import MaximusLink

@Suite struct ModelDraftTests {
    @Test func startsWithWhatIsSavedAndNeverWithAKey() {
        #expect(ModelDraft(.hosted("inkling-2-small")).hosted == "inkling-2-small")
        let own = OwnModel(address: "http://127.0.0.1:8000/v1", name: "mine")
        let draft = ModelDraft(.own(own))
        #expect(draft.isOwn && draft.own == own && draft.choice == .own(own) && !draft.hasKey)
    }

    @Test func aKeyIsCheckedAndTidied() throws {
        var draft = ModelDraft(.usual)
        #expect(try draft.checked().key == nil)
        draft.key = " made-up-key \n"
        #expect(try draft.checked().key?.reveal() == "made-up-key")
        draft.key = "two words"
        #expect(throws: ModelDraft.Unusable(words: ModelKey.Unusable.unreadable.words)) { try draft.checked() }
    }

    @Test func anOwnServerNeedsAnAddressAndAName() {
        var draft = ModelDraft(.usual)
        draft.isOwn = true
        #expect(throws: ModelDraft.Unusable(words: OwnModel.Problem.noAddress.words)) { try draft.checked() }
        draft.own = OwnModel(address: "http://10.0.0.2:8000/v1", name: "mine")
        #expect((try? draft.checked().choice) == .own(draft.own))
    }

    @Test func thePlaceIsNamedAsPeopleKnowIt() {
        #expect(ModelChoice.usual.place == "OpenRouter")
        #expect(ModelChoice.own(OwnModel(address: "http://localhost:8000/v1", name: "a")).place == "this Mac")
        #expect(ModelChoice.own(OwnModel(address: "https://box.example/v1", name: "a")).place == "box.example")
    }
}
