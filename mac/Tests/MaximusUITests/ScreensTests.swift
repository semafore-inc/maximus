import AppKit
import MaximusKit
import Testing

@testable import MaximusUI

/// Made-up screens. No window is opened.
@MainActor struct ScreensTests {
    /// Windows count upwards from the lower left corner of the main display, and pictures count downwards from its top.
    @Test func theDisplaysOfTheWindowsHaveTheNumbersAndPlacesThatInputUses() {
        let list = Screens.list([
            (id: 4, frame: CGRect(x: 0, y: 0, width: 1440, height: 900)),
            (id: 8, frame: CGRect(x: 1440, y: -300, width: 1920, height: 1080)),
            (id: 2, frame: CGRect(x: -800, y: 900, width: 800, height: 600)),
        ])
        #expect(list.all.map(\.id) == [4, 2, 8])
        #expect(list.bounds(1) == CGRect(x: 0, y: 0, width: 1440, height: 900))
        #expect(list.bounds(2) == CGRect(x: -800, y: -600, width: 800, height: 600), "above the main display")
        #expect(list.bounds(3) == CGRect(x: 1440, y: 120, width: 1920, height: 1080))
        #expect(Screens.list([]).count == 0)
    }

    @Test func everyDisplayWithACursorOrADrawingGetsAPanelAndTheMainOneAlways() throws {
        let circle = try Action(["v": 1, "epoch": 1, "task": "t", "rev": 1, "ask": 1, "id": "d", "frame": 1, "display": 3, "kind": "circle", "x": 500, "y": 500, "w": 100, "h": 100])
        #expect(ScreenOverlay.displays(cursor: nil, drawings: []) == [1])
        #expect(ScreenOverlay.displays(cursor: 2, drawings: [Drawing(action: circle)]) == [1, 2, 3])
    }
}
