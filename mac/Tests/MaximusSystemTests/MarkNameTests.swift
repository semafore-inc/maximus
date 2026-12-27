import ApplicationServices
import MaximusKit
import os
import Testing

@testable import MaximusSystem

/// A mark on the wrong control is worse than none. With names that are nearly the same, or twice the same.
@MainActor @Suite(.serialized) struct MarkNameTests {
    private nonisolated static let pairs = [
        ("Copy Link", "Copy Image"), ("Insert Cell", "Insert Row"), ("Save Link", "Save Image"), ("Delete Row", "Delete"),
        ("Bild kopieren", "Link kopieren"), ("Zeile löschen", "Löschen"), ("Supprimer la ligne", "Supprimer"), ("リンクをコピー", "画像をコピー"),
        ("行を削除", "削除"), ("C#", "C"),
    ]

    private func rig(_ parts: [FakeNode]) -> MarkRig {
        let made = MadeUpScreen()
        made.window(10, CGRect(x: 0, y: 0, width: 1000, height: 1000), parts, isFull: false)
        return MarkRig(made)
    }
    private static func button(_ name: String, _ x: Double, _ y: Double, role: String = "AXButton", _ more: [String: Any] = [:]) -> FakeNode {
        MadeUpScreen.part(role, CGRect(x: x, y: y, width: 80, height: 30), name: name, more)
    }
    private static func frame(_ x: Double, _ y: Double, _ width: Double = 80, _ height: Double = 30) -> ScreenFrame { ScreenFrame(x: x, y: y, width: width, height: height) }
    private func expect(_ rig: MarkRig, _ frame: ScreenFrame?, _ comment: Comment? = nil) async {
        #expect(await rig.wait { rig.mark?.place != nil }, comment)
        #expect(rig.mark?.frame == frame, comment)
    }

    // MARK: Names that are nearly the same

    @Test(arguments: pairs) func theOtherOneIsNeverMarkedInstead(_ one: String, _ other: String) async {
        for (wanted, there) in [(one, other), (other, one)] {
            let rig = rig([Self.button(there, 200, 200)])
            rig.point(240, 215, wanted, id: "on it")
            await expect(rig, nil, "\(wanted) is not \(there), right below the estimate")
            rig.session.clearDrawings()
            rig.point(330, 215, wanted, id: "near")
            await expect(rig, nil, "\(wanted) is not \(there)")
            rig.session.clearDrawings()
            rig.point(800, 900, wanted, id: "far")
            await expect(rig, nil, "\(wanted) is not \(there), the only one in the window")
        }
    }

    /// The estimate is on the wrong one, but the name is not.
    @Test(arguments: pairs) func theFullNameCountsMoreThanThePlace(_ one: String, _ other: String) async {
        for (wanted, beside) in [(one, other), (other, one)] {
            let rig = rig([Self.button(beside, 200, 200), Self.button(wanted, 200, 240)])
            rig.point(240, 215, wanted, id: "near")
            await expect(rig, Self.frame(200, 240), "\(wanted) and not \(beside)")
            rig.session.clearDrawings()
            rig.point(800, 900, wanted, id: "far")
            await expect(rig, Self.frame(200, 240), "\(wanted) and not \(beside), from far away")
        }
    }

    /// A link that is called "Copy" would do, if nothing else in the window were called "Copy link".
    @Test func aFullNameFartherAwayCountsMoreThanTheKindRightThere() async {
        let rig = rig([Self.button("Copy", 200, 200, role: "AXLink"), Self.button("Copy link", 700, 800)])
        rig.point(240, 215, "Copy link")
        await expect(rig, Self.frame(700, 800))
    }

    @Test func theSignsDecideBetweenTheSameWords() async {
        let rig = rig([Self.button("Zoom -", 200, 200), Self.button("Zoom +", 290, 200), Self.button("Save", 200, 400), Self.button("Save…", 290, 400)])
        rig.point(240, 215, "Zoom +", id: "a")
        await expect(rig, Self.frame(290, 200))
        rig.session.clearDrawings()
        rig.point(285, 415, "Save…", id: "b")
        await expect(rig, Self.frame(290, 400))
    }

    /// Lists and pages use the same part again for something else.
    @Test(arguments: pairs) func theMarkGoesWhenItsPartGetsTheOtherName(_ one: String, _ other: String) async {
        for (before, after) in [(one, other), (other, one)] {
            let part = Self.button(before, 200, 200), rig = rig([part])
            rig.point(210, 210, before)
            await expect(rig, Self.frame(200, 200))
            rig.change { part.values[kAXTitleAttribute] = after }
            #expect(await rig.wait { rig.session.drawings.isEmpty }, "\(before) became \(after)")
        }
    }

    @Test func theMarkGoesWhenItsCellHoldsMore() async {
        let field = MadeUpScreen.part("AXTextField", CGRect(x: 204, y: 205, width: 100, height: 20), [], [kAXValueAttribute: "Delete"])
        let rig = rig([MadeUpScreen.part("AXCell", CGRect(x: 200, y: 200, width: 150, height: 30), [field])])
        rig.point(320, 215, "Delete")
        await expect(rig, Self.frame(200, 200, 150, 30))
        rig.change { field.values[kAXValueAttribute] = "Delete Row" }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    /// Only what somebody writes in may change around the words.
    @Test func aWordOfAnotherTextLosesItsMark() async {
        let text = MadeUpScreen.part("AXStaticText", CGRect(x: 100, y: 300, width: 800, height: 20), [], [kAXValueAttribute: "Ann: Friday"])
        let rig = rig([text])
        rig.point(170, 310, "Friday")
        await expect(rig, Self.frame(140, 300, 48, 20))
        rig.change { text.values[kAXValueAttribute] = "Bob: Friday" }
        #expect(await rig.wait { rig.session.drawings.isEmpty })
    }

    // MARK: What macOS calls it

    @Test(arguments: [("Open", "Open button", "button"), ("Öffnen", "Taste Öffnen", "Taste"), ("保存", "保存ボタン", "ボタン"), ("OK", "OK button", "button")])
    func theKindMayStandBesideTheName(_ name: String, _ words: String, _ kind: String) async {
        let rig = rig([Self.button(name, 200, 200, [kAXRoleDescriptionAttribute: kind]), Self.button("Print", 200, 300)])
        rig.point(320, 215, words)
        await expect(rig, Self.frame(200, 200))
    }

    @Test func aRowIsMeantInTheWordsOfThePerson() async {
        let words = MadeUpScreen.part("AXStaticText", CGRect(x: 104, y: 205, width: 60, height: 20), [], [kAXValueAttribute: "Lissabon"])
        let cell = MadeUpScreen.part("AXCell", CGRect(x: 100, y: 200, width: 150, height: 30), [words])
        let rig = rig([MadeUpScreen.part("AXRow", CGRect(x: 100, y: 200, width: 450, height: 30), [cell], [kAXRoleDescriptionAttribute: "Zeile"])])
        rig.point(130, 215, "Zeile Lissabon", id: "a")
        await expect(rig, Self.frame(100, 200, 450, 30))
        rig.session.clearDrawings()
        rig.point(130, 215, "Lissabon", id: "b")
        await expect(rig, Self.frame(100, 200, 150, 30))
    }

    // MARK: Two that fit equally well

    @Test func betweenTwoWithTheSameNameNobodyGuesses() async {
        let rig = rig([Self.button("Delete", 200, 200), Self.button("Delete", 200, 260)])
        rig.point(240, 245, "Delete", id: "between")
        await expect(rig, nil, "15 from one, and 15 from the other")
        rig.session.clearDrawings()
        rig.point(240, 240, "Delete", id: "nearer")
        await expect(rig, nil, "10 and 20")
        rig.session.clearDrawings()
        rig.point(240, 232, "Delete", id: "clear")
        await expect(rig, Self.frame(200, 200), "2 and 28")
        rig.session.clearDrawings()
        rig.point(240, 262, "Delete", id: "on it")
        await expect(rig, Self.frame(200, 260))
    }

    @Test func aBoxWithTheSameNameDoesNotMakeOneOfTwo() async {
        let row = MadeUpScreen.part("AXRow", CGRect(x: 100, y: 100, width: 600, height: 60), [Self.button("Edit", 110, 110), Self.button("Edit", 500, 110)], name: "Edit")
        let rig = rig([row])
        rig.point(800, 900, "Edit")
        await expect(rig, nil)
    }

    @Test func anIconAndTheTextBelowItAreNotTwoOfAKind() async {
        let icon = MadeUpScreen.part("AXImage", CGRect(x: 200, y: 200, width: 40, height: 40), [], [kAXDescriptionAttribute: "Settings"])
        let words = MadeUpScreen.part("AXStaticText", CGRect(x: 190, y: 246, width: 60, height: 16), [], [kAXValueAttribute: "Settings"])
        let rig = rig([icon, words])
        rig.point(220, 243, "Settings")
        #expect(await rig.wait { rig.mark?.frame != nil })
    }

    @Test func betweenTwoSameWordsNobodyGuesses() async {
        let text = MadeUpScreen.part("AXStaticText", CGRect(x: 100, y: 300, width: 800, height: 20), [], [kAXValueAttribute: "One harbour and one more harbour, far away."])
        let rig = rig([text])
        // "harbour" is at 132 to 188, and at 300 to 356.
        rig.point(244, 310, "harbour", id: "between")
        await expect(rig, nil)
        rig.session.clearDrawings()
        rig.point(310, 325, "harbour", id: "clear")
        await expect(rig, Self.frame(300, 300, 56, 20))
    }

    /// The other one lies behind another window, so the person sees only one.
    @Test func whatNobodySeesIsNoSecondOne() async {
        let made = MadeUpScreen()
        made.window(11, CGRect(x: 190, y: 255, width: 200, height: 200), [], bundle: "com.example.other")
        made.window(10, CGRect(x: 0, y: 0, width: 1000, height: 1000), [Self.button("Delete", 200, 200), Self.button("Delete", 200, 260)])
        let rig = MarkRig(made)
        rig.point(240, 245, "Delete")
        await expect(rig, Self.frame(200, 200))
    }

    // MARK: While a step happens

    /// The app under a step answers one question after the other.
    @Test func aMarkAsksNothingWhileAStepReadsOrPresses() async throws {
        let save = Self.button("Save", 200, 200), rig = rig([save])
        rig.point(210, 210, "Save")
        await expect(rig, Self.frame(200, 200))
        rig.finder.hold(true)
        rig.change { save.values[kAXPositionAttribute] = CGPoint(x: 300, y: 300) }
        try await Task.sleep(for: .milliseconds(700))
        #expect(rig.mark?.frame == Self.frame(200, 200), "it stays as it is")
        rig.finder.hold(false)
        #expect(await rig.wait { rig.mark?.frame == Self.frame(300, 300) })
    }
}
