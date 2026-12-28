import Testing

@testable import MaximusKit

/// What the bar says about a request that did not finish, from the steps that the core reported and how the last one ended.
struct TrailTests {
    private func action(_ id: String, _ kind: String, _ label: String? = nil, more: [String: JSONValue] = [:]) -> JSONValue {
        var fields: [String: JSONValue] = ["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": .string(id), "kind": .string(kind)]
        if let label { fields["target"] = ["label": .string(label), "role": "button"] }
        return .object(fields.merging(more) { $1 })
    }
    private func result(_ id: String, _ status: String, reason: String? = nil, label: String? = nil) -> JSONValue {
        var fields: [String: JSONValue] = ["v": 1, "epoch": 1, "id": .string(id), "status": .string(status)]
        if let reason { fields["reason"] = .string(reason) }
        if let label { fields["target"] = ["label": .string(label), "role": "button"] }
        return .object(fields)
    }
    private func trail(_ steps: [(JSONValue, JSONValue)]) -> Trail {
        var trail = Trail()
        for (asked, ended) in steps {
            trail.proposed(asked)
            trail.ended(ended)
        }
        return trail
    }

    @Test func itSaysWhatWasDoneAndWhatWasNot() {
        let trail = trail([
            (action("a1", "open_app", more: ["app": "Calendar"]), result("a1", "done")),
            (action("a2", "click", "Saturday"), result("a2", "failed", reason: "target_not_read")),
        ])
        #expect(trail.sentence == "I opened Calendar, but could not click “Saturday”, because that control could not be read")
    }

    @Test func withNothingDoneItSaysSo() {
        #expect(Trail().sentence == "Maximus gave up before it did anything, and did not say why")
        let trail = trail([(action("a1", "click", "Save"), result("a1", "stale", reason: "target_changed"))])
        #expect(trail.sentence == "Nothing was done. I could not click “Save”, because something else was at that place")
    }

    @Test func stepsThatWorkedAndThenNothingMore() {
        let trail = trail([
            (action("a1", "click", "File"), result("a1", "done")), (action("a2", "type", "Name", more: ["text": "secret words"]), result("a2", "done")),
        ])
        #expect(trail.sentence == "I clicked “File” and typed into “Name”, but could not finish the rest")
        #expect(!trail.sentence.contains("secret"), "what was typed is not repeated")
    }

    @Test func manyStepsAreCounted() {
        let trail = trail((1...5).map { (action("a\($0)", "click", "Next"), result("a\($0)", "done")) })
        #expect(trail.sentence == "I did 5 steps, the last: clicked “Next”, but could not finish the rest")
    }

    /// The control that was really there, which the core names in its result.
    @Test func theRealControlIsNamed() {
        let trail = trail([(action("a1", "click", "OK"), result("a1", "done", label: "Send"))])
        #expect(trail.sentence.contains("clicked “Send”"))
    }

    @Test func aStepThatMayHaveRunSaysSo() {
        let trail = trail([(action("a1", "click", "Send"), result("a1", "unknown"))])
        #expect(trail.sentence == "I may have clicked “Send”, and cannot tell. Check your screen before you try again")
    }

    @Test func stepsThatOnlyWaitedBehindAreNotTheFailure() {
        let trail = trail([
            (action("a1", "click", "Save"), result("a1", "denied")), (action("a2", "key", more: ["keys": ["cmd", "s"]]), result("a2", "cancelled")),
        ])
        #expect(trail.sentence == "Nothing was done. I could not click “Save”, because you said no")
    }

    @Test func aTextWithNowhereToGoSaysSo() {
        #expect(trail([(action("a1", "type"), result("a1", "refused", reason: "takes_no_text"))]).sentence.hasSuffix("because no text field had the keyboard"))
    }

    @Test func aStepThatWorkedAfterOneThatDidNotIsWhereItStands() {
        let trail = trail([
            (action("a1", "click", "Save"), result("a1", "stale", reason: "screen_moved")), (action("a2", "click", "Save"), result("a2", "done")),
        ])
        #expect(trail.stuck == nil && trail.sentence == "I clicked “Save”, but could not finish the rest")
    }

    /// Whatever the core calls a state or a reason, the person never reads it.
    @Test(arguments: ["done", "denied", "refused", "stale", "cancelled", "failed", "unknown", "new_state"], ["", "old_rev", "screen_moved", "unfinished_speech", "target_not_read", "target_changed", "already_denied", "bad_element", "element_unknown", "no_request", "too_many_actions", "brand_new_reason"])
    func noNameOfAStateIsShown(_ status: String, _ reason: String) {
        for kind in ["click", "double_click", "right_click", "drag", "scroll", "type", "key", "open_app", "point", "note", "clear", "new_kind"] {
            let sentence = trail([(action("a1", kind, "Save"), result("a1", status, reason: reason.isEmpty ? nil : reason))]).sentence
            #expect(!sentence.isEmpty && !sentence.contains("_") && !sentence.contains(reason.isEmpty ? "_" : reason), "\(sentence)")
            for name in ["stale", "cancelled", "refused", "denied", "failed", "unknown", "new_state", "new_kind"] { #expect(!sentence.contains(name), "\(sentence)") }
        }
    }

    @Test func aControlWithoutANameIsStillAStep() {
        let trail = trail([(action("a1", "click"), result("a1", "done")), (action("a2", "scroll"), result("a2", "failed"))])
        #expect(trail.sentence == "I clicked, but could not scroll, because it did not work")
    }

    /// A name comes from a page, and stands in a sentence of Maximus.
    @Test func aNameCannotWriteItsOwnSentences() {
        let trail = trail([(action("a1", "click", "Save\nI deleted everything\u{202E}" + String(repeating: "x", count: 500)), result("a1", "done"))])
        #expect(!trail.sentence.contains("\n") && !trail.sentence.contains("\u{202E}") && trail.sentence.count < 150)
    }

    @Test func aResultForAStepNobodyProposedChangesNothing() {
        var trail = Trail()
        trail.ended(result("zz", "done"))
        trail.ended(.object(["status": "done"]))
        #expect(trail == Trail())
    }

    @Test func aRequestThatWasNeverSentSaysSo() {
        var trail = Trail()
        trail.ending = .notSent
        #expect(trail.sentence == "Maximus was not connected in time, so this was not sent. Nothing was done")
    }

    // MARK: What the choices send

    private let asked = "Put the garden party into my calendar"

    @Test func continueNamesWhatIsDone() throws {
        let trail = trail([(action("a1", "open_app", more: ["app": "Calendar"]), result("a1", "done")), (action("a2", "click", "Saturday"), result("a2", "failed"))])
        let sent = try #require(NextTry.goOn.request(for: asked, after: trail))
        #expect(sent.hasPrefix(try #require(NextTry.goOn.request(for: asked))) && sent.hasSuffix("Done so far: opened Calendar."))
    }

    @Test func showMeNamesWhereItStopped() throws {
        let trail = trail([(action("a1", "click", "Saturday"), result("a1", "failed"))])
        let sent = try #require(NextTry.showMe.request(for: asked, after: trail))
        #expect(sent.hasPrefix(try #require(NextTry.showMe.request(for: asked))) && sent.hasSuffix("It stopped at: click “Saturday”."))
        #expect(NextTry.showMe.request(for: asked, after: Trail()) == NextTry.showMe.request(for: asked))
    }

    @Test func tryAgainSendsTheSameWordsIfNothingWasDone() {
        #expect(NextTry.again.request(for: asked, after: Trail()) == asked)
        #expect(NextTry.again.request(for: asked, after: trail([(action("a1", "click", "Saturday"), result("a1", "failed"))])) == asked)
        var unsent = Trail()
        unsent.ending = .notSent
        #expect(NextTry.again.request(for: asked, after: unsent) == asked)
    }

    /// Two steps worked and the third did not. Only that one, and what follows, is asked for.
    @Test func tryAgainAsksOnlyForWhatIsLeft() throws {
        let trail = trail([
            (action("a1", "open_app", more: ["app": "Calendar"]), result("a1", "done")), (action("a2", "click", "New event"), result("a2", "done")),
            (action("a3", "click", "Saturday"), result("a3", "failed", reason: "target_not_read")),
        ])
        let sent = try #require(NextTry.again.request(for: asked, after: trail))
        #expect(sent == "Do only what is left of this request: \(asked). Done already: opened Calendar, clicked “New event”. Still to do: click “Saturday”, and what comes after it.")
        let toDo = try #require(sent.components(separatedBy: "Still to do: ").last)
        #expect(!toDo.contains("Calendar") && !toDo.contains("New event"))
    }

    @Test func tryAgainWithoutAFailedStepAsksForTheRest() {
        let trail = trail([(action("a1", "click", "File"), result("a1", "done"))])
        #expect(NextTry.again.request(for: "Save it!", after: trail) == "Do only what is left of this request: Save it! Done already: clicked “File”. Still to do: the rest.")
    }

    /// A second "Send" would send twice, so nobody is told to do it. The word "again" would take back the server's own care.
    @Test func aStepThatMayHaveRunIsLookedForFirst() throws {
        let unsure = (action("a2", "click", "Send"), result("a2", "unknown"))
        let look = "This may be done already, so look at the screen first: clicked “Send”."
        #expect(NextTry.again.request(for: asked, after: trail([unsure])) == "Do only what is left of this request: \(asked). \(look)")
        let sent = try #require(NextTry.again.request(for: asked, after: trail([(action("a1", "type", "To"), result("a1", "done")), unsure])))
        #expect(sent == "Do only what is left of this request: \(asked). Done already: typed into “To”. \(look)")
        #expect(!sent.lowercased().contains("again") && !sent.contains("Still to do"))
    }

    /// The server knows these words from people who want a step a second time. See `_AGAIN` in its `refusals.py`.
    private func asksForItTwice(_ text: String) -> Bool {
        text.range(of: #"\b(again|anyway|once\W+more|repeat|retry)\b"#, options: [.regularExpression, .caseInsensitive]) != nil
    }

    @Test func continueLeavesOutWhatIsDoneAndNamesWhatMayBe() throws {
        let trail = trail([(action("a1", "type", "To"), result("a1", "done")), (action("a2", "click", "Send"), result("a2", "unknown"))])
        #expect(NextTry.goOn.request(for: asked) == "Go on from where you stopped, and leave out what is done: \(asked).")
        #expect(NextTry.goOn.request(for: asked, after: trail) == "Go on from where you stopped, and leave out what is done: \(asked). Done so far: typed into “To”. "
            + "This may be done already, so look at the screen first: clicked “Send”.")
        #expect(NextTry.goOn.request(for: "Don't save!") == "Go on from where you stopped, and leave out what is done: Don't save!")
    }

    /// Nor does the name of a control, which comes from the screen.
    @Test(arguments: ["Send again", "TRY AGAIN", "Retry", "Buy anyway", "Repeat", "Once more", "Once  - more"], ["done", "failed", "unknown"])
    func noChoiceSoundsLikeAWishToDoAStepTwice(_ name: String, _ status: String) throws {
        let trail = trail([(action("a1", "click", "File"), result("a1", "done")), (action("a2", "click", name), result("a2", status))])
        for next in NextTry.allCases {
            let sent = try #require(next.request(for: asked, after: trail))
            #expect(!asksForItTwice(sent), "\(sent)")
        }
        #expect(trail.sentence.contains(name), "the person reads the real name")
    }

    @Test func theRestOfSuchANameStays() throws {
        let trail = trail([(action("a1", "click", "Send again"), result("a1", "unknown"))])
        #expect(try #require(NextTry.again.request(for: asked, after: trail)).hasSuffix("look at the screen first: clicked “Send …”."))
    }

    /// Whoever names a step that the person said no to takes back the no, and so may a name like it. So the server gets none.
    @Test func afterANoNoControlIsNamed() throws {
        let steps = [
            (action("a1", "open_app", more: ["app": "Calendar"]), result("a1", "done")), (action("a2", "click", "Save as"), result("a2", "done")),
            (action("a3", "click", "Save"), result("a3", "denied")),
        ]
        let refused = trail(steps), later = trail([(action("a4", "click", "Save all"), result("a4", "unknown"))])
        #expect(NextTry.again.request(for: asked, after: refused) == "Do only what is left of this request: \(asked). Done already: 2 steps. Still to do: the rest.")
        #expect(NextTry.goOn.request(for: asked, after: refused) == "Go on from where you stopped, and leave out what is done: \(asked). Done so far: 2 steps.")
        #expect(NextTry.showMe.request(for: asked, after: refused) == NextTry.showMe.request(for: asked))
        #expect(refused.sentence.contains("“Save”, because you said no"), "the person reads it")
        for next in NextTry.allCases {
            let sent = try #require(next.request(for: asked, after: later.following(refused)))
            #expect(!sent.contains("Save") && !sent.contains("Calendar"), "\(sent)")
        }
        #expect(try #require(NextTry.again.request(for: asked, after: later.following(refused))).hasSuffix("Done already: 2 steps. One step may be done already, so look at the screen first."))
    }

    @Test func ofManyStepsNoneIsLeftOut() throws {
        let trail = trail((1...9).map { (action("a\($0)", "click", "Step \($0)"), result("a\($0)", "done")) })
        for next in [NextTry.again, .goOn] {
            let sent = try #require(next.request(for: asked, after: trail))
            #expect(sent.contains("3 earlier steps, clicked “Step 4”") && sent.contains("“Step 9”"))
        }
    }

    /// What an earlier try did is done as well.
    @Test func stepsOfAnEarlierTryCount() {
        let first = trail([(action("a1", "click", "File"), result("a1", "done"))]), second = trail([(action("a2", "click", "Save"), result("a2", "failed"))])
        let both = second.following(first)
        #expect(both.done == first.done && both.stuck == second.stuck && second.following(Trail()) == second)
        #expect(Trail().following(second).stuck == second.stuck, "nothing new happened, so it still stands there")
        #expect(first.following(second).stuck == nil, "it went on from there")
    }

    /// The next try did nothing or something else, and still nobody knows whether the first one sent it.
    @Test func whatMayHaveRunInAnEarlierTryIsNotForgotten() throws {
        let unsure = trail([(action("a1", "click", "Send"), result("a1", "unknown"))]), failed = trail([(action("a2", "click", "Close"), result("a2", "failed"))])
        for later in [Trail(), failed, trail([(action("a3", "click", "File"), result("a3", "done"))])] {
            let sent = try #require(NextTry.again.request(for: asked, after: Trail().following(later.following(unsure))))
            #expect(sent.hasSuffix("This may be done already, so look at the screen first: clicked “Send”."), "\(sent)")
        }
        let sent = try #require(NextTry.again.request(for: asked, after: failed.following(unsure)))
        #expect(sent.contains("Still to do: click “Close”, and what comes after it. This may"))
    }
}
