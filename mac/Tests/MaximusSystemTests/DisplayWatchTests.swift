import CoreGraphics
import MaximusKit
import ScreenCaptureKit
import Testing

@testable import MaximusSystem

/// Two made-up displays side by side. Nothing asks the system.
@MainActor struct DisplayWatchTests {
    private let clock = ManualClock()
    private let turns = Turns()
    private let watch: DisplayWatch

    @MainActor final class Turns {
        var all: [Int] = []
        var panes: [Pane]? = []
        var asked = 0
        var list = DisplayList(
            [.init(id: 1, bounds: CGRect(x: 0, y: 0, width: 1000, height: 800)), .init(id: 2, bounds: CGRect(x: 1000, y: 0, width: 2000, height: 1200))],
            main: 1)
    }

    init() {
        let turns = turns
        watch = DisplayWatch(clock: clock, displays: { turns.list }) {
            turns.asked += 1
            return turns.panes
        }
        watch.onTurn = { turns.all.append($0) }
    }

    @Test func theDisplayOfTheWindowInFrontIsShown() {
        #expect(watch.shown == 1)
        watch.front(CGRect(x: 1200, y: 100, width: 600, height: 400))
        #expect(watch.shown == 2 && turns.all == [2])
        watch.front(CGRect(x: 1300, y: 100, width: 600, height: 400))
        #expect(turns.all == [2], "the same display again is no turn")
        #expect(watch.frontPart(on: 2) == ScreenPart(x: 150, y: 1000.0 / 12, width: 300, height: 4000.0 / 12))
        #expect(watch.frontPart(on: 1) == nil)
        watch.front(nil)
        #expect(watch.shown == 2 && watch.frontPart(on: 2) == nil)
    }

    @Test func aPointerThatRestsOnAnotherDisplayTurnsThePicturesThereByItself() {
        watch.pointer(at: CGPoint(x: 1500, y: 300))
        clock.advance(by: DisplayFollow.restMs - 1)
        #expect(turns.all.isEmpty)
        clock.advance(by: 1)
        #expect(turns.all == [2])
        watch.pointer(at: CGPoint(x: 10, y: 10))
        watch.pointer(at: CGPoint(x: 1500, y: 300))
        clock.advance(by: 2 * DisplayFollow.restMs)
        #expect(turns.all == [2], "it only passed over the other one")
    }

    @Test func aStepTurnsThePicturesToItsDisplayAndTheyGoBackAfterwards() {
        watch.front(CGRect(x: 10, y: 10, width: 100, height: 100))
        watch.step(on: 2)
        #expect(turns.all == [2])
        clock.advance(by: DisplayFollow.stepMs)
        #expect(turns.all == [2, 1])
    }

    @Test func aStepOnADisplayThatIsNotThereTurnsNothing() {
        watch.step(on: 5)
        watch.step(on: 0)
        clock.advance(by: 10_000)
        #expect(turns.all.isEmpty && watch.shown == 1)
    }

    @Test func whenTheShownDisplayIsUnpluggedTheMainOneIsShown() {
        watch.front(CGRect(x: 1200, y: 100, width: 600, height: 400))
        turns.list = DisplayList([.init(id: 1, bounds: CGRect(x: 0, y: 0, width: 1000, height: 800))], main: 1)
        watch.look()
        #expect(watch.shown == 1 && turns.all == [2, 1])
        #expect(watch.id == 1)
    }

    @Test func afterAPressTheWindowsAreLookedAtOnceAndTheDisplayOfTheOneInFrontIsShown() {
        turns.panes = [Pane(number: 1, process: 77, bundle: "com.example.app", frame: CGRect(x: 1100, y: 50, width: 500, height: 500), layer: 0)]
        watch.frontChanged()
        watch.frontChanged()
        #expect(turns.asked == 0, "the window is still on its way")
        clock.advance(by: DisplayWatch.settleMs)
        #expect(turns.asked == 1 && turns.all == [2])
        turns.panes = nil
        watch.frontChanged()
        clock.advance(by: DisplayWatch.settleMs)
        #expect(turns.asked == 2 && watch.shown == 2, "nobody knows, so nothing turns")
    }

    @Test func theWindowInFrontIsTheFirstOrdinaryOneThatIsNotMaximus() {
        func pane(_ number: Int, _ process: pid_t, layer: Int = 0, system: Bool = false) -> Pane {
            Pane(number: number, process: process, bundle: "com.example.\(process)", frame: CGRect(x: number * 10, y: 0, width: 100, height: 100), layer: layer, isSystem: system)
        }
        let panes = [pane(1, 5, layer: Pane.menuBarLayer, system: true), pane(2, 9), pane(3, 7, layer: Pane.menuLayer), pane(4, 7), pane(5, 8)]
        #expect(Pane.front(in: panes, own: 9)?.number == 4)
        #expect(Pane.front(in: [], own: 9) == nil)
    }
}

/// How a sharp view is asked of the system. Nothing here takes a picture.
@MainActor struct DetailSettingsTests {
    @Test func aSharpViewHasEveryPixelOfItsPartAndNoSoundOrPointer() {
        let part = ScreenPart(x: 250, y: 500, width: 100, height: 200)
        let settings = ScreenCapture.detailSettings(for: part, display: CGSize(width: 1440, height: 900), scale: 2)
        #expect(settings.sourceRect == CGRect(x: 360, y: 450, width: 144, height: 180))
        #expect(settings.width == 288 && settings.height == 360)
        #expect(!settings.showsCursor && !settings.capturesAudio)
    }

    @Test func aLargePartIsNoLargerThanThePictureMayBe() {
        let settings = ScreenCapture.detailSettings(for: .whole, display: CGSize(width: 3008, height: 1692), scale: 2)
        #expect(settings.width == ScreenCapture.mostDetailSide && settings.height == 1152)
    }
}
