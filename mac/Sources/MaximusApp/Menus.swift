import AppKit
import MaximusKit
import MaximusUI

/// Every function has a menu item and a key, so nothing needs a mouse.
@MainActor enum MainMenu {
    static func make(_ target: AppDelegate) -> NSMenu {
        func item(_ title: String, _ action: Selector?, _ key: String = "", _ to: AnyObject? = nil) -> NSMenuItem {
            let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
            item.target = to
            return item
        }
        func menu(_ title: String, _ items: [NSMenuItem]) -> NSMenuItem {
            let holder = NSMenuItem()
            holder.submenu = NSMenu(title: title)
            items.forEach { holder.submenu?.addItem($0) }
            return holder
        }
        let main = NSMenu()
        [
            menu(
                "Maximus",
                [
                    item("About Maximus", #selector(NSApplication.orderFrontStandardAboutPanel(_:))),
                    item("Licences...", #selector(AppDelegate.openLicences), "", target),
                    item("Check for updates...", #selector(AppDelegate.checkForUpdates), "", target), .separator(),
                    item("Settings...", #selector(AppDelegate.openSettings), ",", target),
                    item("Set up again...", #selector(AppDelegate.openSetup), "", target), .separator(),
                    item("Quit Maximus", #selector(NSApplication.terminate(_:)), "q"),
                ]),
            menu(
                "Edit",
                [
                    item("Undo", Selector(("undo:")), "z"), item("Redo", Selector(("redo:")), "Z"), .separator(),
                    item("Cut", #selector(NSText.cut(_:)), "x"), item("Copy", #selector(NSText.copy(_:)), "c"),
                    item("Paste", #selector(NSText.paste(_:)), "v"), item("Select All", #selector(NSText.selectAll(_:)), "a"),
                ]),
            menu(
                "Task",
                [
                    item("Show or minimise the bar", #selector(AppDelegate.toggleBar), "b", target),
                    item("Switch between voice and typing", #selector(AppDelegate.switchVoice), "d", target),
                    item("Review", #selector(AppDelegate.review), "r", target),
                    item("Resume", #selector(AppDelegate.resume), "u", target),
                    item("Stop", #selector(AppDelegate.stopTask), ".", target),
                    item("Pause or continue sending the screen", #selector(AppDelegate.pauseScreen), "p", target), .separator(),
                    item("Try to connect again", #selector(AppDelegate.retry), "t", target),
                    item("Clear the drawings", #selector(AppDelegate.clearDrawings), "e", target),
                ]),
            menu(
                "Window",
                [
                    item("Practice window", #selector(AppDelegate.openPractice), "1", target),
                    item("Close", #selector(NSWindow.performClose(_:)), "w"),
                ]),
        ].forEach(main.addItem)
        return main
    }
}

/// The menu bar item. While the bar is minimised, it says whether the microphone is on and where the screen goes.
@MainActor final class StatusItem {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let model: AppModel

    init(model: AppModel, delegate: AppDelegate) {
        self.model = model
        let menu = NSMenu()
        for (title, action) in [
            ("Show or minimise the bar", #selector(AppDelegate.toggleBar)), ("Stop", #selector(AppDelegate.stopTask)),
            ("Pause or continue sending the screen", #selector(AppDelegate.pauseScreen)),
            ("Practice window", #selector(AppDelegate.openPractice)), ("Settings...", #selector(AppDelegate.openSettings)),
            ("Set up again...", #selector(AppDelegate.openSetup)),
        ] {
            let entry = NSMenuItem(title: title, action: action, keyEquivalent: "")
            entry.target = delegate
            menu.addItem(entry)
        }
        menu.addItem(.separator())
        menu.addItem(NSMenuItem(title: "Quit Maximus", action: #selector(NSApplication.terminate(_:)), keyEquivalent: ""))
        item.menu = menu
        follow()
    }

    private func follow() {
        withObservationTracking {
            let session = model.session
            let words = "\(session.words.state), \(session.microphone.words.lowercased()), \(session.looking.short)"
            item.button?.image = NSImage(systemSymbolName: session.words.icon, accessibilityDescription: nil)
            item.button?.imagePosition = .imageLeading
            item.button?.title = model.isMinimised ? words : ""
            item.button?.setAccessibilityLabel("Maximus. \(words)")
        } onChange: { [weak self] in
            Task { @MainActor in self?.follow() }
        }
    }
}
