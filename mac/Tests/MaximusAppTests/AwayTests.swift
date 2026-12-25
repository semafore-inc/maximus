import AppKit
import Testing

@testable import MaximusApp

/// The notices about a lock go through the real center for notices between apps, but under made-up names, so that no other app
/// takes the screen for locked. Nothing here reads the state of this Mac.
@MainActor @Suite(.serialized) struct AwayTests {
    @MainActor private final class Desk {
        let center = NotificationCenter()
        let names = Away.Names(
            locked: "org.example.maximus.locked.\(UUID())", unlocked: "org.example.maximus.unlocked.\(UUID())",
            saverBegan: "org.example.maximus.began.\(UUID())", saverEnded: "org.example.maximus.ended.\(UUID())")
        var isLocked: Bool? = false
        var isSealed = false
        var isSaverOn = false
        var now = 1000.0
        /// How long ago the person last used the mouse or the keyboard.
        var usedAgo: Double?
        var changes: [Bool] = []
        var why: String?
        var said: [String] = []
        private(set) var away: Away!

        init(reasons: Set<Away.Reason> = []) {
            away = Away(
                reasons: reasons, read: { [unowned self] in Away.Reading(isLocked: isLocked, isSealed: isSealed, isSaverOn: isSaverOn) }, workspace: center,
                own: center, names: names, usedAgo: { [unowned self] in usedAgo }, now: { [unowned self] in now }, log: { [unowned self] in said.append($0) }
            ) { [unowned self] in
                if changes.last != $0 { changes.append($0) }
                why = $1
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
        try await desk.tell(desk.names.locked, until: [true])
        #expect(center.suspended)
        try await desk.tell(desk.names.unlocked, until: [true, false])
    }

    @Test func theNoticesAreThoseOfMacOS() {
        let names = Away.Names()
        #expect(names.locked == "com.apple.screenIsLocked" && names.unlocked == "com.apple.screenIsUnlocked")
        #expect(names.saverBegan == "com.apple.screensaver.didstart" && names.saverEnded == "com.apple.screensaver.didstop")
    }

    // MARK: When macOS no longer says it there

    /// The one way that Apple documents. It works without any of the others.
    @Test func dataThatIsSealedMeansALock() {
        let desk = Desk()
        desk.post(.NSApplicationProtectedDataWillBecomeUnavailable)
        #expect(desk.changes == [true])
        // It is said a moment before it is so.
        desk.away.look()
        #expect(desk.changes == [true])
        desk.isSealed = true
        desk.away.look()
        desk.isSealed = false
        desk.away.look()
        #expect(desk.changes == [true, false])
        desk.isSealed = true
        desk.away.look()
        desk.post(.NSApplicationProtectedDataDidBecomeAvailable)
        #expect(desk.changes == [true, false, true, false])
    }

    /// Nobody knows then whether the screen is locked. It is said once in the log, and all the time in the bar.
    @Test func noAnswerAtAllCountsAsAway() async throws {
        let desk = Desk()
        desk.isLocked = nil
        for _ in 0..<5 { desk.away.look() }
        #expect(desk.changes == [true] && desk.said.count == 1 && desk.why == Away.unknownWords)
        // A better reason is told by the usual words.
        try await desk.tell(desk.names.locked, until: [true])
        for _ in 0..<300 where desk.why != nil { try await Task.sleep(for: .milliseconds(10)) }
        #expect(desk.why == nil)
        DistributedNotificationCenter.default().postNotificationName(.init(desk.names.unlocked), object: nil)
        for _ in 0..<300 where desk.why == nil { try await Task.sleep(for: .milliseconds(10)) }
        #expect(desk.changes == [true] && desk.why == Away.unknownWords, "an unlock is no answer for the next lock")
        desk.isLocked = false
        desk.away.look()
        #expect(desk.changes == [true, false] && desk.why == nil && desk.said.count == 1)
    }

    @Test func noAnswerEndsNoLock() {
        let desk = Desk()
        desk.isLocked = true
        desk.away.look()
        desk.isLocked = nil
        desk.away.look()
        #expect(desk.changes == [true])
        desk.isLocked = false
        desk.away.look()
        #expect(desk.changes == [true, false])
    }

    /// The key is also missing while the screen is not locked, so only a notice shows that it is gone.
    @Test func aReadingThatContradictsTheNoticeIsSaidOnce() async throws {
        let desk = Desk()
        for _ in 0..<5 { desk.away.look() }
        #expect(desk.said.isEmpty)
        try await desk.tell(desk.names.locked, until: [true])
        desk.away.look()
        #expect(desk.said.isEmpty, "the reading may come a moment later")
        for _ in 0..<5 { desk.away.look() }
        #expect(desk.said.count == 1 && desk.changes == [true])
    }

    /// Nobody looks at the screen then, and it often comes just before a lock.
    @Test func theScreenSaverCountsAsALock() async throws {
        let desk = Desk()
        try await desk.tell(desk.names.saverBegan, until: [true])
        try await desk.tell(desk.names.saverEnded, until: [true, false])
        // Its end is not always told. An unlocked screen shows none.
        try await desk.tell(desk.names.saverBegan, until: [true, false, true])
        try await desk.tell(desk.names.unlocked, until: [true, false, true, false])
    }

    /// Otherwise Maximus would see nothing until the next lock.
    @Test func whoeverUsesAnUnlockedMacHasNoScreenSaver() async throws {
        let desk = Desk()
        desk.usedAgo = 0
        try await desk.tell(desk.names.saverBegan, until: [true])
        desk.now += 1
        desk.usedAgo = 1.5
        desk.away.look()
        #expect(desk.changes == [true], "that was before it began")
        desk.now += 10
        desk.usedAgo = nil
        desk.away.look()
        #expect(desk.changes == [true], "that was no real input")
        desk.usedAgo = 0.5
        desk.isLocked = true
        desk.away.look()
        #expect(desk.changes == [true], "somebody types the password")
        desk.isLocked = nil
        desk.away.look()
        #expect(desk.changes == [true])
        desk.isLocked = false
        desk.away.look()
        #expect(desk.changes == [true, false])
    }

    /// A volume key, for example, may leave it on.
    @Test func aScreenSaverThatStillRunsIsNotOver() async throws {
        let desk = Desk()
        try await desk.tell(desk.names.saverBegan, until: [true])
        (desk.now, desk.usedAgo, desk.isSaverOn) = (desk.now + 10, 0, true)
        desk.away.look()
        #expect(desk.changes == [true])
        desk.isSaverOn = false
        desk.away.look()
        #expect(desk.changes == [true, false])
    }

    /// Nobody tells an app that has just started.
    @Test func aScreenSaverFromBeforeTheStartIsKnown() {
        let reading = Away.Reading(isLocked: false, isSealed: false, isSaverOn: true)
        #expect(Away.reasons(reading, isOnConsole: true, isAsleep: false) == [.saver])
        let desk = Desk(reasons: [.saver])
        desk.isSaverOn = true
        desk.now += 5
        desk.usedAgo = 6
        desk.away.look()
        desk.isSaverOn = false
        desk.away.look()
        #expect(desk.changes.isEmpty, "whoever opened Maximus did so before")
        desk.usedAgo = 0
        desk.away.look()
        #expect(desk.changes == [false])
    }

    /// Its program can take a moment to end. That is not a new one.
    @Test func aProgramThatEndsLateBeginsNoScreenSaver() async throws {
        let desk = Desk()
        try await desk.tell(desk.names.saverBegan, until: [true])
        desk.isSaverOn = true
        try await desk.tell(desk.names.saverEnded, until: [true, false])
        desk.away.look()
        #expect(desk.changes == [true, false])
    }

    /// What Maximus let go of when the screen saver began is no input of the person.
    @Test func whatMaximusSentItselfEndsNoScreenSaver() async throws {
        let desk = Desk()
        try await desk.tell(desk.names.saverBegan, until: [true])
        desk.now += 2
        desk.usedAgo = 1.9
        desk.away.look()
        #expect(desk.changes == [true])
        #expect(Away.realUse(anyAgo: 5, ownAgo: nil) == 5 && Away.realUse(anyAgo: 1, ownAgo: 30) == 1)
        #expect(Away.realUse(anyAgo: 5, ownAgo: 5.01) == nil && Away.realUse(anyAgo: 5, ownAgo: 4) == nil)
    }

    /// The mouse was used, but a lock that only a notice told of still holds.
    @Test func inputEndsNoLock() async throws {
        let desk = Desk()
        try await desk.tell(desk.names.saverBegan, until: [true])
        try await desk.tell(desk.names.locked, until: [true])
        try await Task.sleep(for: .milliseconds(200))
        (desk.now, desk.usedAgo) = (desk.now + 10, 0)
        for _ in 0..<3 { desk.away.look() }
        #expect(desk.changes == [true])
    }

    // MARK: All of it together

    @Test func theScreenIsBackOnlyWhenEveryReasonIsGone() async throws {
        let desk = Desk()
        desk.post(NSWorkspace.screensDidSleepNotification)
        desk.isLocked = true
        desk.away.look()
        desk.post(NSWorkspace.screensDidWakeNotification)
        #expect(desk.changes == [true])
        desk.isLocked = false
        try await desk.tell(desk.names.unlocked, until: [true, false])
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
        try await desk.tell(desk.names.locked, until: [true])
        for _ in 0..<3 { desk.away.look() }
        #expect(desk.changes == [true])
        try await desk.tell(desk.names.unlocked, until: [true, false])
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
        #expect(Away.reasons(Away.Reading(isLocked: false, isSealed: false), isOnConsole: nil, isAsleep: false).isEmpty)
        #expect(Away.reasons(Away.Reading(isLocked: nil, isSealed: false), isOnConsole: nil, isAsleep: false) == [.unknown])
        #expect(Away.words(for: [.unknown]) == Away.unknownWords && Away.words(for: [.unknown, .locked]) == nil && Away.words(for: []) == nil)
        #expect(Away.reasons(Away.Reading(isLocked: true, isSealed: true), isOnConsole: false, isAsleep: true) == [.locked, .sealed, .switched, .asleep])
    }
}
