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

    @Test func chartChangesWhileTheSentenceIsStillBeingSpoken() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("chart"))
        var wordsWhenItChanged: String?
        play(demo) {
            if wordsWhenItChanged == nil, demo.world.chart == .bar { wordsWhenItChanged = demo.session.transcript }
        }
        let words = try #require(wordsWhenItChanged)
        #expect(words.hasPrefix("Turn this into a bar chart"))
        #expect(!words.hasSuffix("below it"))
        #expect(demo.world.legend == .below)
    }

    @Test func correctionDropsThePie() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("correction"))
        var charts: Set<PracticeWorld.Chart> = []
        play(demo) { charts.insert(demo.world.chart) }
        #expect(charts == [.bar])
        #expect(demo.server.results["click Pie"] == "stale")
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
        #expect(pausedAt.count * 20 >= 1500, "it waits for the person's hands to rest")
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

    @Test func emailWaitsForAsLongAsItTakes() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("email"))
        play(demo, limitMs: 3_600_000)
        #expect(demo.world.sentTo.isEmpty)
        let approval = try #require(demo.session.approval)
        #expect(approval.details.contains(Detail("To", "priya@example.com")))
        #expect(approval.details.contains(Detail("Subject", "Spring bookings chart")))
        demo.session.answer(approval, yes: true)
        play(demo)
        #expect(demo.world.sentTo == ["priya@example.com"])
    }

    @Test func aNoSendsNothing() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("email"))
        play(demo, limitMs: 120_000)
        demo.session.answer(try #require(demo.session.approval), yes: false)
        play(demo)
        #expect(demo.world.sentTo.isEmpty)
        #expect(demo.world.text["body"] == Story.message)
        #expect(demo.session.reply == "Not sent. The draft is still open.")
    }

    @Test func anEditWhileTheCardIsOpenAsksAgain() throws {
        let demo = Demo(clock: clock)
        demo.server.play(try chapter("email"))
        play(demo, limitMs: 120_000)
        let first = try #require(demo.session.approval)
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
        clock.advance(by: 2600)
        #expect(demo.session.bar == .working)
        demo.personPressed("Line")
        #expect(demo.session.bar == .paused)
        #expect(demo.world.chart == .line)
    }

    /// The story is written for the stand-in. The Rust core asks more often, so here only its promise is tested.
    @Test(.enabled(if: RustCore.isLinked))
    func theRustCoreSendsNothingWithoutAYes() throws {
        for part in Story.chapters {
            let clock = ManualClock()
            let demo = Demo(clock: clock, core: try RustCore(settings: AppSettings().core))
            demo.server.play(part)
            for _ in 0..<3000 { clock.advance(by: 20) }
            #expect(demo.world.sentTo.isEmpty, "\(part.id)")
            #expect(!demo.session.hasFailed, "\(part.id)")
        }
    }
}
