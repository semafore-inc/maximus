import AppKit
import ApplicationServices
import Carbon.HIToolbox
import Foundation
import MaximusKit
import os

/// What a list is read from. The real one asks macOS; tests answer with a made-up screen.
struct ControlScreen: Sendable {
    let isAllowed: @Sendable () -> Bool
    let isTypingPassword: @Sendable () -> Bool
    /// Front to back. Nothing if macOS did not say.
    let panes: @Sendable () -> [Pane]?
    let app: @Sendable (pid_t) -> Element
    /// The app whose menus are in the menu bar.
    let menuBarApp: @Sendable () -> pid_t?
    /// What is in front there, or what this app has there.
    let at: @Sendable (CGPoint, pid_t?) -> Element?

    static let real = ControlScreen(
        isAllowed: { AXIsProcessTrusted() }, isTypingPassword: { IsSecureEventInputEnabled() }, panes: Pane.onScreen,
        app: { Element.app($0) }, menuBarApp: { NSWorkspace.shared.menuBarOwningApplication?.processIdentifier },
        at: { Element.at($0, in: $1) })
}

/// Lists the controls on a display through Accessibility. Reads only, and on a thread of its own, so that neither a step nor
/// Stop waits for it.
public final class ControlLister: ControlListing, @unchecked Sendable {
    /// What moves in the meantime makes a list worthless, so a slow app gets none.
    nonisolated static let longest: TimeInterval = 1.5

    private let queue = DispatchQueue(label: "maximus.controls", qos: .userInitiated)
    private let hidden: HiddenApps
    private let screen: ControlScreen
    private let clock: any SessionClock
    private let displays: @MainActor (Int) -> CGRect?
    private let isStopped = OSAllocatedUnfairLock(initialState: false)
    /// Hears how each reading ended and how long it took, for the count in Settings.
    @MainActor var onEnd: ((ControlReadingEnd) -> Void)?

    @MainActor init(
        hidden: HiddenApps, screen: ControlScreen, clock: any SessionClock, displays: @escaping @MainActor (Int) -> CGRect?
    ) {
        (self.hidden, self.screen, self.clock, self.displays) = (hidden, screen, clock, displays)
    }

    @MainActor public func list(display: Int, reply: @escaping @MainActor (ControlReadingEnd) -> Void) {
        guard let area = displays(display) else { return reply(.none(.silent)) }
        isStopped.withLock { $0 = false }
        let version = hidden.version, began = clock.nowMs
        queue.async { [self] in
            let read = readNow(area)
            Task { @MainActor in
                // The person hid an app in the meantime. What was read may be from it.
                let end: ControlReadingEnd =
                    switch read {
                    case _ where version != hidden.version: .none(.stopped)
                    case .success(let controls): .whole(ControlList(controls, began: began, ended: clock.nowMs))
                    case .failure(let gap): .none(gap)
                    }
                onEnd?(end)
                reply(end)
            }
        }
    }

    @MainActor public func stop() { isStopped.withLock { $0 = true } }

    /// Asks other apps and waits for their answers, so never call it on the main thread.
    nonisolated func readNow(_ area: CGRect) -> Result<[ListedControl], ControlReadingEnd.Gap> {
        var search = ControlSearch(
            screen: screen, area: area, hidden: hidden.now, own: ProcessInfo.processInfo.processIdentifier,
            deadline: Date().addingTimeInterval(Self.longest), isStopped: { [isStopped] in isStopped.withLock { $0 } })
        do {
            return .success(try search.run())
        } catch let gap as ControlReadingEnd.Gap {
            return .failure(gap)
        } catch {
            return .failure(.silent)
        }
    }
}
