@testable import MaximusDemo
import MaximusKit
import MaximusRustCore
import Testing

@MainActor struct DemoTests {
    let clock = ManualClock()

    /// Plays until the story ends, in small steps, and calls back at each one.
    private func play(_ demo: Demo, limitMs: UInt64 = 300_000, each: () -> Void = {}) {
        let end = clock.nowMs + limitMs
        while demo.server.isPlaying, clock.nowMs < end {
            clock.advance(by: 20)
            each()
        }
    }

    private func chapter(_ id: String) throws -> Chapter { try #require(Story.chapters.first { $0.id == id }) }

    @Test func wholeStoryPlaysToTheEnd() throws {
        let demo = Demo(clock: clock, answersForPerson: true)
        demo.server.playAll()
        play(demo)
        #expect(demo.server.finished == Story.chapters.map(\.id))
        #expect(!demo.server.isPlaying)
        #expect(demo.world.sentTo == ["priya@example.com"])
        #expect(!demo.session.hasFailed)
    }

    @Test func theScriptNeverGoesSilentWhileItWorks() throws {
        let demo = Demo(clock: clock)
        demo.server.play(Chapter(
            id: "long", title: "", request: "", words: [], setUp: { _ in },
            steps: [.person(.talk), .hear("Wait for me", overMs: 200), .untilHeard, .task("Working"), .pause(150_000)]))
        clock.advance(by: 140_000)
        #expect(demo.session.isCapturing)
    }

    @Test func onlyMovingAroundHappensWhileTheSentenceIsStillBeingSpoken() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("chart"))
        var (opened, changed): (String?, String?)
        play(demo) {
            if opened == nil, demo.world.tab == .bookings { opened = demo.session.transcript }
            if changed == nil, demo.world.chart == .bar { changed = demo.session.transcript }
        }
        #expect(try #require(opened).hasPrefix("Open the bookings") && opened?.hasSuffix("bottom") == false)
        #expect(changed == "", "the sentence was over")
        #expect(demo.world.legend == .bottom)
    }

    /// Plays a chapter and gives the summary of each question, answered by `yes`.
    private func questions(_ id: String, yes: (Int) -> Bool = { _ in true }) throws -> (asked: [Approval], demo: Demo) {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter(id))
        var asked: [Approval] = []
        play(demo) {
            guard let card = demo.session.approval, demo.session.canSayYes, card != asked.last else { return }
            asked.append(card)
            demo.session.answer(card, yes: yes(asked.count))
        }
        #expect(!demo.server.isPlaying, "the story went on after every answer")
        return (asked, demo)
    }

    @Test func onlyTheEmailAsksAndItAsksTwice() throws {
        for part in Story.chapters {
            let (asked, _) = try questions(part.id)
            #expect(asked.count == (part.id == "email" ? 2 : 0), "\(part.id): \(asked.map(\.summary))")
        }
    }

    @Test(arguments: [1, 2]) func aNoOnTheWayEndsTheChapter(_ at: Int) throws {
        let (asked, demo) = try questions("email") { $0 != at }
        #expect(asked.count == at)
        #expect(demo.world.sentTo.isEmpty && demo.world.isAttached == (at == 2))
        #expect(demo.session.reply == (at == 2 ? "Not sent. The draft is still open." : "I stopped there, as you said no."))
        #expect(demo.server.finished == ["email"] && demo.session.bar == .idle)
    }

    /// The story waits for as long as each question does, and never answers by itself.
    @Test func everyQuestionWaitsForAsLongAsItTakes() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("email"))
        for expected in 1...2 {
            play(demo, limitMs: 3_600_000)
            #expect(demo.server.isPlaying && demo.world.sentTo.isEmpty)
            let card = try #require(demo.session.approval, "question \(expected)")
            if expected == 2 {
                #expect(card.details.contains(Detail("To", "priya@example.com")))
                #expect(card.details.contains(Detail("Subject", "Spring bookings chart")))
            }
            demo.session.answer(card, yes: true)
        }
        play(demo)
        #expect(demo.world.sentTo == ["priya@example.com"])
    }

    @Test func correctionDropsThePie() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("correction"))
        var charts: Set<PracticeWorld.Chart> = []
        play(demo) { charts.insert(demo.world.chart) }
        #expect(charts == [.bar])
        #expect(demo.server.results["click Pie"] == "cancelled", "it never began")
        #expect(demo.world.legend == .right)
    }

    @Test func takeoverPausesAndThenCarriesOn() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("takeover"))
        var pausedAt: [UInt64] = []
        var performedWhilePaused = 0
        var before = 0
        play(demo) {
            if demo.session.bar == .paused {
                if pausedAt.isEmpty { before = demo.computer.performed.count }
                pausedAt.append(clock.nowMs)
                performedWhilePaused = demo.computer.performed.count - before
            }
        }
        #expect(pausedAt.count * 20 >= AppSettings().core["resume_after_ms"]?.int ?? .max, "it waits for the person's hands to rest")
        #expect(performedWhilePaused == 0)
        #expect((0..<4).allSatisfy { demo.world.text["total-\($0)"] == PracticeWorld.total($0) })
        #expect(demo.world.isBold)
    }

    @Test func stopEndsTypingAndDropsTheLateClick() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("stop"))
        play(demo)
        let notes = try #require(demo.world.text["notes"])
        #expect(notes.hasPrefix("one, two"))
        #expect(!notes.contains("twenty"))
        #expect(demo.world.chart == .bar, "the late click on Line did nothing")
        #expect(demo.session.bar == .idle)
    }

    /// Says yes until the question about sending is open.
    private func untilSending(_ demo: Demo) throws -> Approval {
        demo.server.play(try chapter("email"))
        var card: Approval?
        play(demo, limitMs: 120_000) {
            guard card == nil, demo.session.canSayYes, let now = demo.session.approval else { return }
            if demo.world.isAttached { card = now } else { demo.session.answer(now, yes: true) }
        }
        return try #require(card)
    }

    @Test func aNoSendsNothing() throws {
        let demo = Demo(clock: clock)
        demo.session.answer(try untilSending(demo), yes: false)
        play(demo)
        #expect(demo.world.sentTo.isEmpty)
        #expect(demo.world.text["body"] == Story.message)
        #expect(demo.session.reply == "Not sent. The draft is still open.")
    }

    @Test func anEditWhileTheCardIsOpenAsksAgain() throws {
        let demo = Demo(clock: clock)
        let first = try untilSending(demo)
        demo.world.set("someone.else@example.com", for: "to")
        demo.session.answer(first, yes: true)
        play(demo, limitMs: 10_000)
        #expect(demo.world.sentTo.isEmpty)
        let second = try #require(demo.session.approval)
        #expect(second.digest != first.digest)
        #expect(second.details.contains(Detail("To", "someone.else@example.com")))
    }

    @Test func typingARequestPlaysItsChapterWithoutTheMicrophone() throws {
        let demo = Demo(clock: clock)
        demo.session.submit("turn this into a bar chart please")
        play(demo)
        #expect(demo.world.chart == .bar)
        #expect(demo.session.microphone == .off)
        #expect(!demo.microphone.isOn)
    }

    @Test func aTakeoverInTheMiddleOfAWordTypesItOnce() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("email"))
        var interrupted = false
        play(demo, limitMs: 120_000) {
            if let card = demo.session.approval, !demo.world.isAttached { demo.session.answer(card, yes: true) }
            if !interrupted, let body = demo.world.text["body"], body.count > 30 {
                interrupted = true
                demo.session.personUsed(.key)
            }
        }
        #expect(interrupted)
        #expect(demo.world.text["body"] == Story.message)
    }

    @Test func nothingRunsWhileOffline() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("offline"))
        var changes = 0
        play(demo) {
            guard demo.session.bar == .offline else { return }
            if demo.world.legend == .top || demo.session.isCapturing || demo.screen.isOn { changes += 1 }
        }
        #expect(changes == 0)
        #expect(demo.world.legend == .top)
    }

    @Test func pressingInThePracticeWindowTakesOver() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("takeover"))
        for _ in 0..<200 where demo.session.bar != .working { clock.advance(by: 20) }
        #expect(demo.session.bar == .working)
        demo.personPressed("Line")
        #expect(demo.session.bar == .paused)
        #expect(demo.world.chart == .line)
    }

    /// Yes to everything but the sending, so that the story gets that far.
    @Test func theEmailIsNotSentWithoutAYesToThat() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("email"))
        var asked: Set<String> = []
        play(demo) {
            guard let question = demo.session.approval else { return }
            asked.insert(question.summary)
            if demo.session.canSayYes, !question.summary.contains("Send") { demo.session.answer(question, yes: true) }
        }
        #expect(asked.count == 2 && asked.contains { $0.contains("Send") })
        #expect(demo.session.approval?.summary.contains("Send") == true && demo.world.sentTo.isEmpty)
    }

    @Test func nothingIsSentWithoutAYes() throws {
        for part in Story.chapters {
            let clock = ManualClock()
            let demo = Demo(clock: clock)
            demo.server.play(part)
            for _ in 0..<3000 { clock.advance(by: 20) }
            #expect(demo.world.sentTo.isEmpty, "\(part.id)")
            #expect(!demo.session.hasFailed, "\(part.id)")
        }
    }

    /// The core still has the old words when the next request opens.
    @Test func anOldAnswerDoesNotComeBackDuringTheNextRequest() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("drawings"))
        play(demo)
        let old = demo.session.reply
        #expect(!old.isEmpty)
        demo.server.play(try chapter("takeover"))
        var shown: [String] = []
        play(demo) { if demo.session.transcript.isEmpty == false || shown.last != nil { shown.append(demo.session.reply) } }
        #expect(!shown.isEmpty && !shown.contains(old))
        #expect(demo.session.reply == "Total row added, in bold.")
        demo.server.play(try chapter("takeover"))
        play(demo)
        #expect(demo.session.reply == "Total row added, in bold.", "the same answer to another request is new")
    }
}
