import Foundation
import MaximusKit
import MaximusLink
import Testing

@testable import MaximusServer

@Suite struct OrderTests {
    let files = ServerFiles(folder: URL(filePath: "/app/Server/arm64"))
    let places = ServerPlaces(spent: URL(filePath: "/data/spent.json"), log: URL(filePath: "/logs/server.log"))

    private func order(_ model: ModelChoice, usd: Double = 5, inherited: [String: String] = [:]) -> ServerOrder {
        ServerOrder(LocalWish(model: model, usdPerDay: usd), files: files, places: places, port: 4711, inherited: inherited)
    }

    @Test func listensOnThisMacOnly() {
        let command = order(.usual).command
        #expect(command.first == "/app/Server/arm64/bin/python3")
        #expect(command.suffix(6) == ["--host", "127.0.0.1", "--port", "4711", "--ask-for-token", "--ask-for-key"])
    }

    @Test func aHostedModelHasItsFileAndItsLimits() {
        let given = order(.hosted("inkling-2-small"), usd: 2.5).environment
        #expect(given["MAXIMUS_MODEL_SERVICE"] == "openrouter")
        #expect(given["MAXIMUS_MODEL_FILE"] == "/app/Server/arm64/models/inkling-2-small.json")
        #expect(given["MAXIMUS_MODEL_USD_PER_DAY"] == "2.5")
        #expect(given["MAXIMUS_MODEL_USD_PER_SESSION"] == "2.5")
        #expect(given["MAXIMUS_MODEL_SPENT_FILE"] == "/data/spent.json")
        #expect(given["MAXIMUS_TOKEN"] == nil, "other programs of the person can read an environment")
    }

    @Test func anOwnModelHasItsAddressAndNoService() {
        let given = order(.own(OwnModel(address: "http://10.0.0.2:8000/v1", name: "mine", kind: "holo4-35b-fp8"))).environment
        #expect(given["MAXIMUS_MODEL_SERVICE"] == nil)
        #expect(given["MAXIMUS_MODEL_URL"] == "http://10.0.0.2:8000/v1")
        #expect(given["MAXIMUS_MODEL"] == "mine")
        #expect(given["MAXIMUS_MODEL_FILE"] == "/app/Server/arm64/models/holo4-35b-fp8.json")
        #expect(order(.own(OwnModel(address: "http://10.0.0.2:8000/v1", name: "mine"))).environment["MAXIMUS_MODEL_FILE"] == nil)
    }

    @Test func littleOfThePersonsOwnEnvironmentIsHandedOn() {
        let given = order(.usual, inherited: ["HOME": "/home", "OPENAI_API_KEY": "x", "PYTHONPATH": "/evil", "MAXIMUS_LOOP": "old"]).environment
        #expect(given["HOME"] == "/home")
        #expect(given["OPENAI_API_KEY"] == nil && given["PYTHONPATH"] == nil && given["MAXIMUS_LOOP"] == nil)
    }
}

@Suite struct ModelKeyTests {
    @Test func isTidiedAndNeverShowsItself() throws {
        let key = try ModelKey("  sk-made-up-1234 \n")
        #expect(key.reveal() == "sk-made-up-1234")
        for shown in ["\(key)", String(reflecting: key), String(describing: Optional(key))] { #expect(!shown.contains("1234")) }
        var dumped = ""
        dump(key, to: &dumped)
        #expect(!dumped.contains("1234"))
    }

    @Test func refusesWhatIsNoKey() {
        #expect(throws: ModelKey.Unusable.empty) { try ModelKey("  \n") }
        for wrong in ["two words", "line\nbreak", "schlüssel", String(repeating: "k", count: 5000)] {
            #expect(throws: ModelKey.Unusable.unreadable) { try ModelKey(wrong) }
        }
    }

    @Test func eachPlaceHasAKeyOfItsOwn() {
        #expect(ModelChoice.usual.keyOwner == ModelChoice.hosted("inkling-2-small").keyOwner)
        let owner = { ModelChoice.own(OwnModel(address: $0, name: "a")).keyOwner }
        #expect(owner("http://Box.local:8000/v1") == "http://box.local:8000")
        #expect(owner("https://box.local/v1") == owner("https://BOX.local:443/other"))
        // Without encryption, or at another port, it is another place.
        #expect(Set(["https://box.local/v1", "http://box.local/v1", "https://box.local:9999/v1"].map(owner)).count == 3)
    }
}
