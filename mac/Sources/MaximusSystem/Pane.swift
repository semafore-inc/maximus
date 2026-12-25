import AppKit
import CoreGraphics
import Foundation

/// A window as macOS lays it on the screen, with nothing of what is in it.
struct Pane: Equatable, Sendable {
    let number: Int
    let process: pid_t
    let bundle: String?
    let frame: CGRect
    let layer: Int
    /// Drawn by macOS itself, such as the background of the menu bar.
    var isSystem = false

    static let dock = "com.apple.dock"
    static let finder = "com.apple.finder"
    /// These draw behind every window, and nothing there can be pressed.
    static let backgrounds: Set<String> = [dock, "com.apple.wallpaper.agent", "com.apple.WindowManager"]
    static let menuBarLayer = Int(CGWindowLevelForKey(.mainMenuWindow))
    static let statusLayer = Int(CGWindowLevelForKey(.statusWindow))
    static let menuLayer = Int(CGWindowLevelForKey(.popUpMenuWindow))
    static let dockLayer = Int(CGWindowLevelForKey(.dockWindow))

    var isMenuBar: Bool { isSystem && layer == Self.menuBarLayer }
    var isDock: Bool { bundle == Self.dock && layer == Self.dockLayer }
    var isDesktop: Bool { bundle == Self.finder && layer < 0 }
    /// Not a menu, which has nothing but its items, nor what macOS puts at the edges.
    var isWindow: Bool { !isSystem && !isDock && !isBackground && !isDesktop && ![Self.menuLayer, Self.statusLayer].contains(layer) }
    var isBackground: Bool { layer < 0 && (isSystem || bundle.map(Self.backgrounds.contains) ?? false) }

    /// Front to back. Nothing if macOS did not say.
    @Sendable static func onScreen() -> [Pane]? {
        guard let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] else { return nil }
        var bundles: [pid_t: String?] = [:]
        return all.compactMap { info in
            guard info[kCGWindowAlpha as String] as? Double != 0 else { return nil }
            return Pane(info) { process in
                if let known = bundles[process] { return known }
                let bundle = NSRunningApplication(processIdentifier: process)?.bundleIdentifier
                bundles[process] = .some(bundle)
                return bundle
            }
        }
    }
}

extension Pane {
    init?(_ info: [String: Any], bundle: (pid_t) -> String?) {
        guard let window = HiddenApps.Window(info), let number = info[kCGWindowNumber as String] as? Int,
            let layer = info[kCGWindowLayer as String] as? Int
        else { return nil }
        self.init(
            number: number, process: window.process, bundle: bundle(window.process), frame: window.frame, layer: layer,
            isSystem: info[kCGWindowOwnerName as String] as? String == "Window Server")
    }
}

extension CGRect {
    /// What is left of it under these, in pieces.
    func remaining(under covers: [CGRect]) -> [CGRect] {
        covers.reduce(isEmpty ? [] : [self]) { pieces, cover in pieces.flatMap { $0.without(cover) } }
    }

    private func without(_ cover: CGRect) -> [CGRect] {
        let common = intersection(cover)
        guard !common.isNull, !common.isEmpty else { return [self] }
        return [
            CGRect(x: minX, y: minY, width: width, height: common.minY - minY),
            CGRect(x: minX, y: common.maxY, width: width, height: maxY - common.maxY),
            CGRect(x: minX, y: common.minY, width: common.minX - minX, height: common.height),
            CGRect(x: common.maxX, y: common.minY, width: maxX - common.maxX, height: common.height),
        ].filter { $0.width > 0 && $0.height > 0 }
    }

    /// Everything that is compared with NaN is false, and nothing useful comes of it.
    var isNumber: Bool { [origin.x, origin.y, width, height].allSatisfy(\.isFinite) }

    var middle: CGPoint { CGPoint(x: midX, y: midY) }
    var area: CGFloat { width * height }

    func isNearly(_ other: CGRect, within points: CGFloat) -> Bool {
        abs(minX - other.minX) <= points && abs(minY - other.minY) <= points && abs(maxX - other.maxX) <= points
            && abs(maxY - other.maxY) <= points
    }
}

extension [CGRect] {
    /// Large enough that a person can see and press it.
    var largest: CGRect? { filter { $0.width >= 3 && $0.height >= 3 }.max { $0.area < $1.area } }
}
