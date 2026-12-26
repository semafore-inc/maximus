import MaximusKit
import Testing

/// What the person reads about the download that speech needs.
@Suite struct HearingWordsTests {
    static let all: Int64 = 707_000_000

    private func words(_ state: HearingFilesState, _ here: HeardHere = .later) throws -> HearingWords { try #require(HearingWords(state, here: here)) }

    @Test func aMacThatCannotDoItOffersNothing() { #expect(HearingWords(.impossible, here: .never) == nil) }

    /// Nobody should press it without knowing how much it is, where it comes from and on which terms.
    @Test func theSizeIsThereBeforeTheFirstPress() throws {
        let words = try words(.missing(left: Self.all, of: Self.all))
        #expect(words.button == .init("Download 707 MB", .load))
        #expect(words.text.contains("707 MB") && words.text.contains("English only"))
        let more = try #require(words.more)
        #expect(more.contains("huggingface.co") && more.contains("github.com"))
        #expect(more.contains("NVIDIA Open Model License") && more.contains("Apache 2.0"))
        #expect(words.fraction == nil && words.canWait)
    }

    /// Nobody may believe that the sound stays on the Mac already, or that they cannot speak yet.
    @Test func theOfferSaysWhatChangesAndWhatHappensUntilThen() throws {
        for left in [1, Self.all] {
            let text = try words(.missing(left: left, of: Self.all)).text
            #expect(text.contains("Until then, what you say goes to your server as sound") && !text.contains("you can type"))
        }
        let offer = try words(.missing(left: Self.all, of: Self.all)).text
        #expect(offer.contains("the sound never leaves it") && offer.contains("“yes” or “no”"))
        let ready = try words(.ready, .everything).text
        let soon = try words(.ready).text
        #expect(soon.contains("Until then, it leaves as sound") && !soon.contains("never"))
        #expect(ready.contains("the sound never leaves it") && ready.contains("“yes” or “no”") && !ready.contains("Until then"))
    }

    /// Whoever had it before was told that no sound leaves. That stays true while it is loaded again.
    @Test func whileItIsLoadedAgainNothingSpeaksOfSoundThatLeaves() throws {
        for state in [.missing(left: 1, of: Self.all), .missing(left: Self.all, of: Self.all), .ready] as [HearingFilesState] {
            let text = try words(state, .notNow).text
            #expect(!text.contains("as sound") && text.contains("microphone"), "\(text)")
        }
    }

    /// Nobody has to load 700 MB again because a disk was busy.
    @Test func filesThatCannotBeReadAreNotDamaged() throws {
        let words = try words(.failed(.unreadable, left: 0), .notNow)
        #expect(words.button == .init("Try again", .load) && words.canWait && words.kind == .care)
        #expect(words.text.contains("nothing has to be downloaded") && !words.text.contains("MB"))
    }

    @Test func itSaysWhatHappensAfterQuitting() throws {
        #expect(try words(.loading(done: 1, of: Self.all)).more == "If you quit Maximus, it goes on at the next start.")
    }

    @Test func afterABreakItSaysWhatIsLeft() throws {
        let words = try words(.missing(left: 300_000_000, of: Self.all))
        #expect(words.button == .init("Go on", .load))
        #expect(words.text.contains("300 MB of 707 MB") && words.canWait)
    }

    @Test func progressIsOneLine() throws {
        let words = try words(.loading(done: 210_900_000, of: Self.all))
        #expect(words.text == "Downloading: 210 MB of 707 MB")
        #expect(words.button == .init("Pause", .pause) && !words.canWait)
        #expect(abs(try #require(words.fraction) - 0.298) < 0.001)
    }

    /// VoiceOver would otherwise read a number five times a second.
    @Test func progressIsNotAnnouncedAgainAndAgain() throws {
        let first = try words(.loading(done: 1, of: Self.all)), later = try words(.loading(done: 500_000_000, of: Self.all))
        #expect(first.spoken == later.spoken && first.text != later.text)
    }

    @Test(arguments: [(done: Int64(-5), of: Int64(100), 0.0), (200, 100, 1), (5, 0, 0)])
    func theBarNeverLeavesItsFrame(done: Int64, of: Int64, fraction: Double) throws {
        #expect(try words(.loading(done: done, of: of)).fraction == fraction)
    }

    @Test func whileItChecksThereIsNothingToPress() throws {
        let words = try words(.checking)
        #expect(words.button == nil && !words.canWait && words.fraction == nil)
    }

    @Test func whenItIsReadyNothingIsAsked() throws {
        let words = try words(.ready)
        #expect(words.kind == .good && words.button == nil && !words.canWait)
    }

    @Test(arguments: [HearingFilesProblem.offline, .noSpace(needed: 1_450_000_000), .damaged, .other])
    func afterAProblemOneCanTryAgainOrLeaveIt(problem: HearingFilesProblem) throws {
        let words = try words(.failed(problem, left: 300_000_000))
        #expect(words.kind == .care && words.button == .init("Try again", .load) && words.canWait)
        #expect(!words.text.contains("noSpace") && words.text.hasSuffix("."))
        switch problem {
        case .noSpace: #expect(words.text.contains("1.5 GB"))
        // They may have been in use before, and be there still. And often only a part has to come again.
        case .damaged: #expect(words.text.contains("does not use them. 300 MB have to be downloaded again") && !words.text.contains("deleted"))
        case .offline, .other: #expect(words.text.contains("300 MB"))
        case .unreadable: Issue.record("this has a test of its own")
        }
    }

    /// Never more there, and never less to come, than is true.
    @Test func sizesAreRoundedToTheHonestSide() throws {
        #expect(try words(.missing(left: 1, of: Self.all)).text.contains("1 MB of 707 MB"))
        #expect(try words(.loading(done: 706_999_999, of: 706_999_999)).text == "Downloading: 706 MB of 707 MB")
        #expect(try words(.missing(left: 999_100_000, of: 999_100_000)).button?.title == "Download 1 GB")
    }

    @MainActor @Test func onlyAPressReachesTheDownload() throws {
        let files = FakeHearingFiles(.missing(left: Self.all, of: Self.all))
        #expect(files.calls.isEmpty)
        files.press(.load)
        files.press(.pause)
        #expect(files.calls == ["load", "pause"])
    }
}
