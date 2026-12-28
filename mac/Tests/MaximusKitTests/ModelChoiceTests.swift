import Foundation
import Testing

@testable import MaximusKit

@Suite struct ModelChoiceTests {
    private struct Profile: Decodable {
        struct Live: Decodable {}
        let live: Live?
    }

    /// The app must offer what the server has a file for, and at OpenRouter only what can be asked there.
    @Test func theListIsThatOfTheServer() throws {
        let folder = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "../../../server/deploy/models").standardizedFileURL
        let files = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil).filter { $0.pathExtension == "json" }
        #expect(Set(files.map { $0.deletingPathExtension().lastPathComponent }) == Set(KnownModel.all.map(\.id)))
        for file in files {
            let profile = try JSONDecoder().decode(Profile.self, from: Data(contentsOf: file))
            #expect(KnownModel.named(file.deletingPathExtension().lastPathComponent)?.isHosted == (profile.live != nil), "\(file.lastPathComponent)")
        }
    }

    @Test func aChoiceSurvivesBeingSaved() throws {
        for choice in [ModelChoice.usual, .own(OwnModel(address: "http://127.0.0.1:1/v1", name: "a", kind: "holo4-35b-fp8"))] {
            var settings = AppSettings()
            (settings.model, settings.usdPerDay) = (choice, 10)
            let again = try JSONDecoder().decode(AppSettings.self, from: JSONEncoder().encode(settings))
            #expect(again.model == choice && again.usdPerDay == 10)
        }
    }

    @Test func whatIsNotKnownHereBecomesTheUsualOne() throws {
        let old = Data(#"{"model":{"hosted":{"_0":"gone"}},"usdPerDay":-3}"#.utf8)
        let settings = try JSONDecoder().decode(AppSettings.self, from: old)
        #expect(settings.model == .usual && settings.usdPerDay == DailyLimit.usual)
        #expect(ModelChoice.hosted("holo4-35b-fp8").usable == .usual)
    }

    @Test func anOwnModelIsTidied() throws {
        let typed = OwnModel(address: " http://127.0.0.1:8000/v1/ ", name: " mine\n", kind: "nothing")
        #expect(try typed.checked() == OwnModel(address: "http://127.0.0.1:8000/v1", name: "mine"))
    }

    @Test(arguments: [
        ("", "m", OwnModel.Problem.noAddress), ("http://a/v1", " ", .noName), ("a:8000", "m", .unreadable), ("ftp://a", "m", .unreadable),
        ("http://me:pw@a/v1", "m", .unreadable), ("http://a/v1?key=1", "m", .unreadable), ("https://openrouter.ai/api/v1", "m", .hosted),
        ("https://eu.OpenRouter.ai/api/v1", "m", .hosted),
    ])
    func whatCannotBeUsedIsRefused(_ address: String, _ name: String, _ problem: OwnModel.Problem) {
        #expect(throws: problem) { try OwnModel(address: address, name: name).checked() }
    }

    @Test func saysWhenOthersCouldReadAlong() {
        #expect(OwnModel(address: "http://192.168.1.5:8000/v1").isOpenToOthers)
        #expect(!OwnModel(address: "https://192.168.1.5:8000/v1").isOpenToOthers)
        #expect(!OwnModel(address: "http://127.0.0.1:8000/v1").isOpenToOthers)
        #expect(!OwnModel().isOpenToOthers)
    }
}
