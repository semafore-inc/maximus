import AppKit
import Testing

@testable import MaximusApp

@MainActor struct AwayTests {
    @Test func theScreenIsBackOnlyWhenEveryReasonIsGone() {
        let center = NotificationCenter()
        var changes: [Bool] = []
        let away = Away(workspace: center, system: center) { changes.append($0) }
        func post(_ name: String) { center.post(name: Notification.Name(name), object: nil) }
        post(NSWorkspace.screensDidSleepNotification.rawValue)
        post("com.apple.screenIsLocked")
        post(NSWorkspace.screensDidWakeNotification.rawValue)
        #expect(changes == [true])
        post("com.apple.screenIsUnlocked")
        #expect(changes == [true, false])
        withExtendedLifetime(away) {}
    }

    /// macOS says so before it sleeps. A screen that wakes before the lock is open changes nothing.
    @Test func theSleepOfTheMacCountsBeforeItBegins() {
        let center = NotificationCenter()
        var changes: [Bool] = []
        let away = Away(workspace: center, system: center) { changes.append($0) }
        func post(_ name: Notification.Name) { center.post(name: name, object: nil) }
        post(NSWorkspace.willSleepNotification)
        #expect(changes == [true])
        post(NSWorkspace.screensDidSleepNotification)
        post(NSWorkspace.didWakeNotification)
        #expect(changes == [true])
        post(NSWorkspace.screensDidWakeNotification)
        #expect(changes == [true, false])
        withExtendedLifetime(away) {}
    }

    @Test func whatHeldAtTheStartIsKnown() {
        let center = NotificationCenter()
        var changes: [Bool] = []
        let away = Away(reasons: [.locked], workspace: center, system: center) { changes.append($0) }
        center.post(name: Notification.Name("com.apple.screenIsLocked"), object: nil)
        #expect(changes.isEmpty)
        center.post(name: Notification.Name("com.apple.screenIsUnlocked"), object: nil)
        #expect(changes == [false])
        withExtendedLifetime(away) {}
        #expect(Away.reasons(isLocked: nil, isOnConsole: nil, isAsleep: false).isEmpty)
        #expect(Away.reasons(isLocked: true, isOnConsole: false, isAsleep: true) == [.locked, .switched, .asleep])
    }
}
