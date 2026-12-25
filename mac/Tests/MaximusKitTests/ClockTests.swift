import Darwin
import Foundation
import Testing

@testable import MaximusKit

/// The clock of the app and its core. It goes on while the computer sleeps, or nothing would run out in that time.
@MainActor struct ClockTests {
    @Test func itIsTheClockThatGoesOnDuringSleep() {
        let before = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1_000_000
        let now = SystemClock().nowMs
        let after = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1_000_000
        #expect(before <= now && now <= after)
    }

    /// Input and pictures carry a time that stands still during sleep. This Mac may have slept, or not since it started.
    @Test func aTimeThatStandsStillIsPutOnTheClock() {
        let awake = clock_gettime_nsec_np(CLOCK_UPTIME_RAW)
        let slept = Double(clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)) / 1e6 - Double(awake) / 1e6
        let found = SystemClock.time(awakeMs: Double(awake) / 1e6)
        #expect(abs(Double(found) - Double(awake) / 1e6 - slept) < 3)
        #expect(SystemClock.time(awakeMs: 100, slept: 5000) == 5100)
        for strange in [-100, -Double.infinity, Double.infinity, Double.nan] { #expect(SystemClock.time(awakeMs: strange, slept: 0) == 0) }
        #expect(SystemClock.time(awakeMs: 1e300, slept: 0) > 1_000_000_000_000)
    }

    @Test func whatIsDueComesInOrderAndNotEarly() async {
        let clock = SystemClock()
        let start = clock.nowMs
        var came: [(String, UInt64)] = []
        await withCheckedContinuation { done in
            clock.at(start + 60) { came.append(("later", clock.nowMs)); done.resume() }
            clock.at(start + 20) { came.append(("soon", clock.nowMs)) }
            clock.at(0) { came.append(("now", clock.nowMs)) }
            clock.at(start) { came.append(("now too", clock.nowMs)) }
        }
        #expect(came.map(\.0) == ["now", "now too", "soon", "later"])
        #expect(came[2].1 >= start + 20 && came[3].1 >= start + 60)
    }

    /// As after a sleep: everything is due when the app can go on.
    @Test func whatBecameDueMeanwhileComesInOrder() async {
        let clock = SystemClock()
        let start = clock.nowMs
        var came: [Int] = []
        await withCheckedContinuation { done in
            clock.at(start + 45) { done.resume() }
            for step in [30, 10, 40, 20, 10] { clock.at(start + UInt64(step)) { came.append(step) } }
            usleep(80_000)
        }
        #expect(came == [10, 10, 20, 30, 40])
    }

    /// Whoever waits for years is asked again after a day, and no number is too large.
    @Test func noTimeIsTooFarAway() {
        SystemClock().at(.max) {}
    }
}
