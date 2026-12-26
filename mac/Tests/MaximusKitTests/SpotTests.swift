import CoreGraphics
import CoreText
import Foundation
import MaximusDemo
@testable import MaximusKit
import MaximusRustCore
import Testing

/// A small screen with buttons, as a picture.
private struct Scene {
    var words = "Search"
    var at = CGPoint(x: 100, y: 100)
    var shade = 0.93
    var ink = 0.1
    var cursor = false

    var image: CGImage {
        let (width, height) = (600, 300)
        let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        context.setFillColor(CGColor(gray: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        context.setFillColor(CGColor(gray: shade, alpha: 1))
        context.fill(CGRect(origin: at, size: CGSize(width: 100, height: 30)))
        let font = CTFontCreateWithName("Helvetica" as CFString, 15, nil)
        let text = NSAttributedString(string: words, attributes: [
            NSAttributedString.Key(kCTFontAttributeName as String): font,
            NSAttributedString.Key(kCTForegroundColorAttributeName as String): CGColor(gray: ink, alpha: 1),
        ])
        context.textPosition = CGPoint(x: at.x + 25, y: at.y + 10)
        CTLineDraw(CTLineCreateWithAttributedString(text), context)
        if cursor {
            context.setFillColor(CGColor(gray: 0, alpha: 1))
            context.fill(CGRect(x: at.x + 50, y: at.y + 6, width: 1.5, height: 18))
        }
        return context.makeImage()!
    }

    /// The middle of the button, from 0 to 1000 each way.
    static let middle = ScreenPoint(x: 150.0 / 0.6, y: 185.0 / 0.3)
    static let empty = ScreenPoint(x: 450.0 / 0.6, y: 60.0 / 0.3)
}

@MainActor @Suite struct SketchTests {
    private func isSame(_ before: Scene, _ after: Scene, at point: ScreenPoint = Scene.middle) throws -> Bool {
        try #require(ScreenSketch(after.image)).looks(like: try #require(ScreenSketch(before.image)), around: point)
    }

    @Test func whatOnlyLightsUpLooksTheSame() throws {
        #expect(try isSame(Scene(), Scene()))
        #expect(try isSame(Scene(), Scene(shade: 0.8)), "the pointer is over it")
        #expect(try isSame(Scene(), Scene(shade: 0.3, ink: 1)), "it is chosen, and its text gets white")
        #expect(try isSame(Scene(words: ""), Scene(words: "", cursor: true)), "a cursor blinks")
        #expect(try isSame(Scene(words: "", cursor: true), Scene(words: "")))
        #expect(try isSame(Scene(), Scene(words: "Send"), at: Scene.empty), "something else changed")
    }

    @Test func somethingElseInThatPlaceDoesNot() throws {
        #expect(try !isSame(Scene(), Scene(words: "Delete")))
        #expect(try !isSame(Scene(), Scene(at: CGPoint(x: 100, y: 160))), "it moved away")
        #expect(try !isSame(Scene(at: CGPoint(x: 100, y: 160)), Scene()), "it came")
        #expect(try !isSame(Scene(), Scene(at: CGPoint(x: 60, y: 100))), "it moved aside")
    }

    @Test func theSpotBesideAWordIsJudgedByTheWord() throws {
        let beside = ScreenPoint(x: 260.0 / 0.6, y: 185.0 / 0.3)
        #expect(try !isSame(Scene(shade: 1), Scene(words: "Mom", shade: 1), at: beside))
        #expect(try isSame(Scene(shade: 1), Scene(shade: 1), at: beside))
    }

    @Test func anyPointAndAnyPictureCanBeAsked() throws {
        for point in [ScreenPoint(x: 0, y: 0), ScreenPoint(x: 1000, y: 1000), ScreenPoint(x: -5, y: 2000)] {
            #expect(try isSame(Scene(), Scene(), at: point))
        }
        let small = try #require(FakeScreen.picture(shade: 0.5).flatMap { ScreenSketch($0) })
        #expect(try !small.looks(like: #require(ScreenSketch(Scene().image)), around: Scene.middle), "another size")
        #expect(FakeScreen.picture(shade: 0.5, size: 2).flatMap { ScreenSketch($0) } == nil)
    }
}

@Suite struct SeenPicturesTests {
    private func frame(_ number: Int, _ scene: Scene, display: Int = 1) -> CapturedFrame {
        CapturedFrame(number: number, display: display, image: scene.image, changed: [], isFull: true)
    }
    private func seen(_ frames: CapturedFrame...) -> SeenPictures {
        frames.reduce(SeenPictures()) { $0.adding($1, at: UInt64($1.number) * 100) }
    }

    @Test func aSpotIsComparedWithThePictureOfTheStep() {
        let all = seen(frame(1, Scene()), frame(2, Scene(words: "Delete")), frame(3, Scene(words: "Delete")))
        #expect(all.hasMoved(since: 1, display: 1, [Scene.middle]) == true)
        #expect(all.hasMoved(since: 2, display: 1, [Scene.middle]) == false)
        #expect(all.hasMoved(since: 3, display: 1, [Scene.middle]) == false)
        #expect(all.hasMoved(since: 1, display: 1, [Scene.empty, Scene.middle]) == true, "either end of a drag")
    }

    @Test func whatTheAppNeverSawIsNotKnown() {
        let all = seen(frame(1, Scene()), frame(2, Scene(words: "Delete")))
        #expect(all.hasMoved(since: 7, display: 1, [Scene.middle]) == nil)
        #expect(all.hasMoved(since: 1, display: 2, [Scene.middle]) == nil)
        #expect(all.hasMoved(since: nil, display: 1, [Scene.middle]) == nil)
        #expect(all.hasMoved(since: 1, display: 1, []) == nil)
        #expect(SeenPictures().hasMoved(since: 1, display: 1, [Scene.middle]) == nil)
    }

    @Test func whatIsForgottenCountsAsMoved() {
        let all = seen(frame(1, Scene()), frame(2, Scene()))
        #expect(all.withoutSketches.hasMoved(since: 1, display: 1, [Scene.middle]) == true)
        let later = all.withoutSketches.adding(frame(3, Scene()), at: 400)
        #expect(later.hasMoved(since: 2, display: 1, [Scene.middle]) == true)
        #expect(later.hasMoved(since: 3, display: 1, [Scene.middle]) == false)
    }

    /// Ten pictures a second for two minutes, as with a film on the screen.
    @Test func aFilmLeavesAMinuteOfThemInLittleMemory() {
        let still = Scene().image
        let film = (1...1200).reduce(SeenPictures()) { seen, number in
            seen.adding(CapturedFrame(number: number, display: 1, image: still, changed: [], isFull: true), at: UInt64(number) * 100)
        }
        #expect((55...75).contains(film.sketches), "\(film.sketches)")
        for back in [0, 5, 33, 100, 299, 595] {
            #expect(film.hasMoved(since: 1200 - back, display: 1, [Scene.middle]) == false, "\(back)")
        }
        #expect(film.hasMoved(since: 500, display: 1, [Scene.middle]) == true, "forgotten")
        #expect(film.newest(by: 119_800) == 1198 && film.newest(by: 100_050) == 1000, "every number stays for the minute")
    }

    @Test func aChangeIsSeenThroughWhatWasThinnedOut() {
        let film = (1...300).reduce(SeenPictures()) { seen, number in
            seen.adding(frame(number, Scene(words: number < 100 ? "Search" : "Delete")), at: UInt64(number) * 100)
        }
        for number in 80..<100 { #expect(film.hasMoved(since: number, display: 1, [Scene.middle]) == true, "\(number)") }
        for number in 110..<300 { #expect(film.hasMoved(since: number, display: 1, [Scene.middle]) == false, "\(number)") }
    }

    /// A still screen sends no new pictures, so the last one may be old and still show the screen.
    @Test func anOldPictureOfAStillScreenIsNotForgotten() {
        let all = SeenPictures().adding(frame(1, Scene()), at: 100)
        let next = all.adding(frame(2, Scene()), at: 600_000)
        #expect(all.hasMoved(since: 1, display: 1, [Scene.middle]) == false)
        #expect(next.hasMoved(since: 1, display: 1, [Scene.middle]) == false)
    }
}

/// Through the whole app and the real core.
@MainActor @Suite struct SpotInTheAppTests {
    @MainActor private struct Rig {
        let session: Session
        let screen = FakeScreen()
        let server = HostileServer()
        let clock = ManualClock()
        let practice: PracticeComputer

        init() {
            clock.advance(by: 1000)
            practice = PracticeComputer(world: PracticeWorld(), clock: clock)
            session = Session(
                core: RustCore(), screen: screen, microphone: FakeMicrophone(), targets: practice, input: practice, link: server,
                clock: clock, destination: "test")
            session.connect()
            session.submit("Please help")
            server.task()
        }

        let bar = PracticeWorld.find("Bar")!.centre

        /// The scene's button lies where the practice app has its own.
        func show(_ number: Int, _ scene: Scene) {
            var scene = scene
            scene.at = CGPoint(x: bar.x * 0.6 - 50, y: 285 - bar.y * 0.3)
            screen.onFrame?(CapturedFrame(number: number, display: 1, image: scene.image, changed: [], isFull: true, takenAt: clock.nowMs))
        }
        func click(_ id: String, from frame: Int) {
            server.act(id, [
                "kind": "click", "x": .number(bar.x), "y": .number(bar.y), "frame": .number(Double(frame)),
                "target": ["label": "Anything", "role": "button"],
            ])
            for _ in 0..<40 { clock.advance(by: 50) }
        }
        func reason(_ id: String) -> String? {
            server.sent.last { $0.track == "maximus.result" && $0.payload["id"]?.string == id }?.payload["reason"]?.string
        }
    }

    @Test func aClickOnASpotThatChangedIsTurnedBackAndTheNextLookRuns() {
        let rig = Rig()
        rig.show(10, Scene())
        rig.show(11, Scene(words: "Delete"))
        rig.click("a", from: 10)
        #expect(rig.server.statuses("a") == ["stale"] && rig.reason("a") == "screen_moved")
        rig.click("b", from: 11)
        #expect(rig.server.statuses("b") == ["done"])
    }

    /// The answer took so long that nothing is left of the picture it is about.
    @Test func aClickFromAForgottenPictureIsTurnedBackOnce() {
        let rig = Rig()
        rig.show(10, Scene())
        for number in 11...40 {
            for _ in 0..<60 { rig.clock.advance(by: 50) }
            rig.server.task()
            rig.show(number, Scene())
        }
        rig.click("a", from: 10)
        #expect(rig.server.statuses("a") == ["stale"] && rig.reason("a") == "screen_moved")
        rig.click("b", from: 40)
        #expect(rig.server.statuses("b") == ["done"])
    }

    @Test func aSpotThatOnlyLightsUpDoesNotStopTheClick() {
        let rig = Rig()
        rig.show(10, Scene())
        rig.show(11, Scene(shade: 0.8))
        rig.click("a", from: 10)
        #expect(rig.server.statuses("a") == ["done"])
    }

    @Test func theCoreIsToldOnlyWhatIsKnown() throws {
        let told = { (moved: Bool?) in CoreEvent.targetChecked(id: "a", .nothing, moved: moved).json["moved"] }
        #expect(told(true) == true && told(false) == false && told(nil) == nil)
        let look = try CoreEffect(["effect": "check_target", "id": "a", "display": 1, "frame": 7, "x": 1, "y": 2])
        guard case .checkTarget(let check) = look else { Issue.record("no look"); return }
        #expect(check.frame == 7)
    }
}
