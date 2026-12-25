import AppKit
import Testing

@testable import MaximusApp

/// The notices about a lock go through the real center for notices between apps, but under made-up names, so that no other app
/// takes the screen for locked. Nothing here reads the state of this Mac.
@MainActor @Suite(.serialized) struct AwayTests {
    @MainActor private final class Desk {
        let center = NotificationCenter()
        let names = Away.LockNames(begin: "org.example.maximus.locked.\(UUID())", end: "org.example.maximus.unlocked.\(UUID())")
        var isLocked = false
        var changes: [Bool] = []
        private(set) var away: Away!

        init(reasons: Set<Away.Reason> = []) {
            away = Away(reasons: reasons, isLocked: { [unowned self] in isLocked }, workspace: center, names: names) { [unowned self] in
                changes.append($0)
            }
        }
        func post(_ name: Notification.Name) { center.post(name: name, object: nil) }
        /// macOS brings it a moment later.
        func tell(_ name: String, until changed: [Bool]) async throws {
            DistributedNotificationCenter.default().postNotificationName(.init(name), object: nil, userInfo: nil, deliverImmediately: false)
            for _ in 0..<300 where changes != changed { try await Task.sleep(for: .milliseconds(10)) }
            #expect(changes == changed)
        }
    }

    /// macOS suspends the notices for an app that is not active, which Maximus almost never is.
    @Test func aLockIsHeardWhileAnotherAppIsActive() async throws {
        let center = DistributedNotificationCenter.default(), before = center.suspended
        center.suspended = true
        defer { center.suspended = before }
        let desk = Desk()
        try await desk.tell(desk.names.begin, until: [true])
        #expect(center.suspended)
        try await desk.tell(desk.names.end, until: [true, false])
    }

    @Test func theNoticesAreThoseOfMacOS() {
        #expect(Away.LockNames().begin == "com.apple.screenIsLocked" && Away.LockNames().end == "com.apple.screenIsUnlocked")
    }

    @Test func theScreenIsBackOnlyWhenEveryReasonIsGone() async throws {
        let desk = Desk()
        desk.post(NSWorkspace.screensDidSleepNotification)
        desk.isLocked = true
        desk.away.look()
        desk.post(NSWorkspace.screensDidWakeNotification)
        #expect(desk.changes == [true])
        desk.isLocked = false
        try await desk.tell(desk.names.end, until: [true, false])
    }

    @Test func aLockThatNoNoticeToldOfIsReadAndSoIsItsEnd() {
        let desk = Desk()
        desk.away.look()
        #expect(desk.changes.isEmpty)
        desk.isLocked = true
        for _ in 0..<3 { desk.away.look() }
        #expect(desk.changes == [true])
        desk.isLocked = false
        for _ in 0..<3 { desk.away.look() }
        #expect(desk.changes == [true, false])
    }

    /// Without anybody asking, because a still screen brings no picture.
    @Test func theLockIsReadNowAndThen() async throws {
        let desk = Desk()
        desk.isLocked = true
        for _ in 0..<1000 where desk.changes.isEmpty { try await Task.sleep(for: .milliseconds(10)) }
        #expect(desk.changes == [true])
    }

    /// Otherwise a macOS that no longer says it there would send a locked screen.
    @Test func aReadingThatNeverSawTheLockDoesNotEndIt() async throws {
        let desk = Desk()
        try await desk.tell(desk.names.begin, until: [true])
        for _ in 0..<3 { desk.away.look() }
        #expect(desk.changes == [true])
        try await desk.tell(desk.names.end, until: [true, false])
    }

    /// macOS says so before it sleeps. A screen that wakes before the lock is open changes nothing.
    @Test func theSleepOfTheMacCountsBeforeItBegins() {
        let desk = Desk()
        desk.post(NSWorkspace.willSleepNotification)
        #expect(desk.changes == [true])
        desk.post(NSWorkspace.screensDidSleepNotification)
        desk.post(NSWorkspace.didWakeNotification)
        #expect(desk.changes == [true])
        desk.post(NSWorkspace.screensDidWakeNotification)
        #expect(desk.changes == [true, false])
    }

    @Test func whatHeldAtTheStartIsKnown() {
        let desk = Desk(reasons: [.locked])
        desk.isLocked = true
        desk.away.look()
        #expect(desk.changes.isEmpty)
        desk.isLocked = false
        desk.away.look()
        #expect(desk.changes == [false])
        #expect(Away.reasons(isLocked: nil, isOnConsole: nil, isAsleep: false).isEmpty)
        #expect(Away.reasons(isLocked: true, isOnConsole: false, isAsleep: true) == [.locked, .switched, .asleep])
    }
}
