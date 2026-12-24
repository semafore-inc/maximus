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
}
