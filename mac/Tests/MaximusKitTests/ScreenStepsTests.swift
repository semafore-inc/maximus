import Foundation
import MaximusDemo
@testable import MaximusKit
import MaximusRustCore
import Testing

/// What the session does with the screen around a step. The screen, the server and the computer are made up.
@MainActor struct ScreenStepsTests {
    @Test func aStepNamesItsDisplaySoThatThePicturesTurnThere() throws {
        let rig = Rig()
        rig.server.task()
        rig.screen.give(display: 2)
        let place = try #require(PracticeWorld.find("Bar"))
        rig.server.act("a", [
            "kind": "click", "x": .number(place.centre.x), "y": .number(place.centre.y), "frame": 2, "display": 2,
            "target": Target(label: place.label, role: place.role).json,
        ])
        #expect(rig.screen.turnedTo == [2])
        #expect(rig.session.cursor?.display == 2)
        rig.clock.advance(by: 2000)
        #expect(rig.server.statuses("a") == ["done"])
    }

    @Test func aStepWithoutAPlaceTurnsNothing() {
        let rig = Rig()
        rig.server.task()
        rig.server.click("a", on: "notes")
        rig.clock.advance(by: 2000)
        rig.server.act("b", ["kind": "type", "text": "one", "target": ["label": "Notes", "role": "text area"]])
        rig.clock.advance(by: 2000)
        #expect(rig.screen.turnedTo == [1], "only the click has a place")
    }

    /// Right after a shortcut, the server knows no field by name.
    @Test func aTextWithoutATargetGoesToTheFieldWithTheKeyboard() {
        let rig = Rig()
        #expect(rig.server.sent.contains { $0.track == "maximus.hello" && $0.payload["untargeted_type"]?.bool == true })
        rig.server.task()
        rig.server.act("a", ["kind": "type", "text": "one"])
        rig.clock.advance(by: 2000)
        #expect(rig.server.statuses("a") != ["done"], "nothing has the keyboard")
        rig.server.click("b", on: "notes")
        rig.clock.advance(by: 2000)
        rig.server.act("c", ["kind": "type", "text": "two"])
        rig.clock.advance(by: 2000)
        #expect(rig.server.statuses("c") == ["done"] && rig.world.text["notes"] == "two")
    }

    // MARK: A fresh picture at the right moment

    @Test func afterAStepAFreshPictureIsWishedForFromTheMomentItEnded() {
        let rig = Rig()
        rig.server.task()
        rig.server.click("a", on: "Bar")
        #expect(rig.server.fresh.isEmpty)
        rig.clock.advance(by: 2000)
        #expect(rig.server.statuses("a") == ["done"])
        #expect(rig.server.fresh.count == 1)
        #expect(rig.server.fresh[0] <= rig.clock.nowMs && rig.server.fresh[0] + 2000 >= rig.clock.nowMs)
    }

    @Test func afterThePersonPressedOrTypedAFreshPictureIsWishedForAndNotForEveryMoveOfThePointer() {
        let rig = Rig()
        rig.clock.advance(by: 500)
        rig.session.personDid(.pointer)
        #expect(rig.server.fresh.isEmpty)
        rig.session.personDid(.click)
        rig.clock.advance(by: 40)
        rig.session.personDid(.typing)
        #expect(rig.server.fresh == [rig.clock.nowMs - 40, rig.clock.nowMs])
    }

    @Test func picturesAfterAStepSayThatThePlaceOfTheStepMattersMostAndThenTheWindowInFront() throws {
        let rig = Rig()
        let window = ScreenPart(x: 100, y: 100, width: 600, height: 700)
        rig.session.frontWindow = { $0 == 1 ? window : nil }
        rig.server.task()
        rig.screen.give()
        #expect(rig.server.focuses.last == [window])
        let place = try #require(PracticeWorld.find("Bar"))
        rig.server.click("a", on: "Bar")
        rig.clock.advance(by: 2000)
        rig.screen.give()
        let around = ScreenPart(around: place.centre, reach: Session.aimReach)
        #expect(rig.server.focuses.last == [around, window])
        rig.screen.give(display: 2)
        #expect(rig.server.focuses.last == [], "the step and the window are on another display")
        rig.clock.advance(by: Session.aimMs)
        rig.screen.give()
        #expect(rig.server.focuses.last == [window], "what the step did has been seen long ago")
    }

    // MARK: A sharp view of a part

    private func ready(_ rig: Rig, detail: JSONValue? = ["bytes": 60_000]) {
        var message: [String: JSONValue] = ["v": 1, "epoch": 1, "resumed": true, "live": true]
        message["detail"] = detail
        rig.server.onEvent?(.ready(.object(message)))
    }

    private func look(_ rig: Rig, _ fields: [String: JSONValue] = [:]) {
        let ask: [String: JSONValue] = ["v": 1, "epoch": 1, "look": "k7", "display": 1, "x": 400, "y": 300, "w": 200, "h": 150]
        rig.server.onEvent?(.look(.object(ask.merging(fields) { $1 })))
    }

    @Test func aServerThatTakesDetailsGetsASharpViewOfThePlaceOfEachStep() throws {
        let rig = Rig()
        ready(rig)
        rig.server.task()
        rig.server.click("a", on: "Bar")
        rig.clock.advance(by: 2000)
        let place = try #require(PracticeWorld.find("Bar"))
        #expect(rig.screen.detailAsks.count == 1)
        #expect(rig.screen.detailAsks.first?.part == ScreenPart(around: place.centre, reach: Session.detailReach))
        #expect(rig.screen.detailAsks.first?.display == 1)
        let sent = try #require(rig.server.details.first)
        #expect(sent.look == nil && sent.display == 1 && sent.part == rig.screen.detailAsks[0].part && sent.frame >= 1)
    }

    @Test func aServerThatSaidNothingOfDetailsGetsNone() {
        let rig = Rig()
        ready(rig, detail: nil)
        rig.server.task()
        rig.server.click("a", on: "Bar")
        rig.clock.advance(by: 2000)
        look(rig)
        #expect(rig.screen.detailAsks.isEmpty && rig.server.details.isEmpty)
    }

    @Test func theServerCanAskForAPartAndGetsItWithTheNameOfItsQuestion() throws {
        let rig = Rig()
        ready(rig)
        look(rig)
        let sent = try #require(rig.server.details.first)
        #expect(sent.look == "k7" && sent.part == ScreenPart(x: 400, y: 300, width: 200, height: 150))
    }

    @Test func aPartThatReachesOverTheEdgeIsCutThere() {
        let rig = Rig()
        ready(rig)
        look(rig, ["x": 900, "y": -50, "w": 300, "h": 100])
        #expect(rig.server.details.first?.part == ScreenPart(x: 900, y: 0, width: 100, height: 50))
    }

    @Test(arguments: [
        ["display": 0], ["display": 1.5], ["display": "one"], ["x": "left"], ["w": 0], ["h": -4], ["w": 501], ["h": 2000], ["x": 1000],
        ["y": 1e300], ["epoch": 0], ["epoch": 2], ["look": 7], ["look": .string(String(repeating: "k", count: 65))], ["v": 2],
    ] as [[String: JSONValue]]) func aQuestionThatMakesNoSenseGetsNoAnswer(fields: [String: JSONValue]) {
        let rig = Rig()
        ready(rig)
        look(rig, fields)
        #expect(rig.screen.detailAsks.isEmpty && rig.server.details.isEmpty)
    }

    @Test func nothingIsShownSharplyAtAPasswordOrWhileNoPicturesAreSent() {
        let rig = Rig()
        ready(rig)
        rig.session.passwordField(focused: true)
        look(rig)
        #expect(rig.screen.detailAsks.isEmpty)
        rig.session.passwordField(focused: false)
        rig.session.stop()
        rig.clock.advance(by: 100)
        look(rig, ["epoch": 2])
        #expect(rig.screen.detailAsks.isEmpty && rig.server.details.isEmpty)
    }

    @Test func aViewThatComesAfterAnAppWasHiddenIsNotSent() {
        let rig = Rig()
        ready(rig)
        rig.screen.holdsDetails = true
        look(rig)
        rig.session.appsHidden()
        rig.screen.finishDetails()
        #expect(rig.screen.detailAsks.count == 1 && rig.server.details.isEmpty)
    }

    @Test func theServerCannotAskFasterThanTheScreenIsLookedAt() {
        let rig = Rig()
        ready(rig)
        for _ in 0..<20 { look(rig) }
        #expect(rig.screen.detailAsks.count == 1)
        rig.clock.advance(by: Session.detailGapMs)
        look(rig)
        #expect(rig.screen.detailAsks.count == 2)
    }
}
