import MaximusDemo
import Testing

@testable import MaximusKit

/// Plain numbers about the pictures, for the person to look at. Nothing happens because of them.
@MainActor struct PictureNumbersTests {
    private func speed(_ rig: Rig, _ fields: [String: JSONValue] = [:]) {
        let told: [String: JSONValue] = ["v": 1, "epoch": 1, "pictures": 3, "picture_age_ms": 180]
        rig.server.onEvent?(.speed(.object(told.merging(fields) { $1 })))
    }

    @Test func whatTheServerCountedIsKept() {
        let rig = Rig()
        #expect(rig.session.pictureNumbers.arrived == nil && rig.session.pictureNumbers.ageMs == nil)
        speed(rig)
        #expect(rig.session.pictureNumbers.arrived == 3 && rig.session.pictureNumbers.ageMs == 180)
    }

    @Test(arguments: [
        ["v": 2], ["epoch": 0], ["epoch": 2], ["pictures": -1], ["pictures": "many"], ["pictures": 1e9], ["picture_age_ms": -5],
        ["picture_age_ms": 1e300], ["picture_age_ms": .null], ["pictures": 2.5],
    ] as [[String: JSONValue]])
    func numbersThatMakeNoSenseChangeNothing(bad: [String: JSONValue]) {
        let rig = Rig()
        speed(rig)
        speed(rig, ["pictures": 1, "picture_age_ms": 20].merging(bad) { $1 })
        #expect(rig.session.pictureNumbers.arrived == 3 && rig.session.pictureNumbers.ageMs == 180)
    }

    @Test func aLostConnectionForgetsWhatTheServerCounted() {
        let rig = Rig()
        speed(rig)
        rig.server.onEvent?(.connection(up: false))
        #expect(rig.session.pictureNumbers.arrived == nil && rig.session.pictureNumbers.ageMs == nil)
    }

    @Test func nothingElseHappensBecauseOfThem() {
        let rig = Rig()
        let (sent, log) = (rig.server.sent.count, rig.session.log)
        speed(rig)
        #expect(rig.server.sent.count == sent && rig.session.log == log && rig.session.problem == nil)
    }

    @Test func theNumbersAreSaidInPlainWords() {
        #expect(PictureNumbers().rateText == "None now")
        #expect(PictureNumbers(sends: true).rateText == "As many as the connection takes")
        #expect(PictureNumbers(sends: true, rate: 4).rateText == "Up to 4 a second")
        #expect(PictureNumbers(sends: true, rate: 4, arrived: 3).rateText == "Up to 4 a second, 3 arrived in the last second")
        #expect(PictureNumbers().ageText == "Not known yet")
        #expect(PictureNumbers(ageMs: 180).ageText == "180 ms")
        #expect(PictureNumbers(ageMs: 2340).ageText == "2.3 s")
    }
}
