import AppKit
import MaximusKit

/// The displays as the windows of the app know them, with the numbers that the contract gives them.
enum Screens {
    /// - Parameter screens: what the system calls each one, and where it lies as windows count: upwards, from the lower
    ///   left corner of the first one, which is the main display.
    static func list(_ screens: [(id: UInt32, frame: CGRect)]) -> DisplayList {
        guard let main = screens.first else { return DisplayList([], main: 0) }
        // Input and pictures count downwards from the top left corner of the main display.
        let found = screens.map { screen in
            DisplayList.One(
                id: screen.id, bounds: CGRect(x: screen.frame.minX, y: main.frame.height - screen.frame.maxY, width: screen.frame.width, height: screen.frame.height))
        }
        return DisplayList(found, main: main.id)
    }

    @MainActor static var now: [(id: UInt32, screen: NSScreen)] {
        NSScreen.screens.compactMap { screen in
            (screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber).map { ($0.uint32Value, screen) }
        }
    }

    /// The screen of a display by its number. Nothing if it is gone.
    @MainActor static func screen(_ display: Int) -> NSScreen? {
        let all = now
        return list(all.map { ($0.id, $0.screen.frame) }).id(display).flatMap { id in all.first { $0.id == id }?.screen }
    }
}
