import Foundation
import MaximusKit
import Security
import Testing

@testable import MaximusUpdate

@MainActor @Suite struct UpdateTests {
    let clock = ManualClock()

    private final class Work { var now = Doing.nothing }

    private func timing(_ work: Work) -> UpdateTiming { UpdateTiming(clock: clock) { work.now } }

    @Test func withoutATaskTheInstallationWaitsForAMomentOfQuiet() {
        let timing = timing(Work())
        var installed = 0
        timing.whenQuiet { installed += 1 }
        clock.advance(by: UpdateTiming.quietMs - 2000)
        #expect(installed == 0, "the next sentence may follow at once")
        clock.advance(by: 3000)
        #expect(installed == 1)
    }

    @Test func anInstallationWaitsUntilTheTaskIsOver() {
        let work = Work()
        work.now = .working
        let timing = timing(work)
        var installed = 0
        timing.whenQuiet { installed += 1 }
        clock.advance(by: 3_600_000)
        #expect(installed == 0, "however long it takes")
        work.now = .nothing
        clock.advance(by: UpdateTiming.quietMs + 2000)
        #expect(installed == 1)
        clock.advance(by: 60_000)
        #expect(installed == 1, "only once")
    }

    @Test func aShortBreakBetweenTwoRequestsIsNotTheEnd() {
        let work = Work()
        work.now = .working
        let timing = timing(work)
        var installed = 0
        timing.whenQuiet { installed += 1 }
        for _ in 0..<20 {
            work.now = .nothing
            clock.advance(by: UpdateTiming.quietMs - 2000)
            work.now = .working
            clock.advance(by: 2000)
        }
        #expect(installed == 0)
    }

    /// The core carries a task on after a short loss of the connection.
    @Test func aLostConnectionCountsAsATaskForAWhile() {
        let work = Work()
        work.now = .offline
        let timing = timing(work)
        var installed = 0
        timing.whenQuiet { installed += 1 }
        clock.advance(by: UpdateTiming.offlineMs - 2000)
        #expect(installed == 0)
        clock.advance(by: 4000)
        #expect(installed == 1, "a server that is gone for good does not keep updates away")
    }

    /// As one does that this version is too old for. The update may be what helps.
    @Test func aServerThatKeepsHangingUpDoesNotKeepUpdatesAway() {
        let work = Work()
        let timing = timing(work)
        var installed = 0
        timing.whenQuiet { installed += 1 }
        for _ in 0..<10 {
            work.now = .offline
            clock.advance(by: 13_000)
            work.now = .nothing
            clock.advance(by: 2000)
        }
        #expect(installed == 1)
    }

    /// A task that was running goes on just after the connection is back.
    @Test func aConnectionThatIsBackIsNotYetQuiet() {
        let work = Work()
        work.now = .offline
        let timing = timing(work)
        var installed = 0
        timing.whenQuiet { installed += 1 }
        clock.advance(by: 60_000)
        work.now = .nothing
        clock.advance(by: UpdateTiming.quietMs - 2000)
        #expect(installed == 0)
        work.now = .working
        clock.advance(by: 600_000)
        #expect(installed == 0)
    }

    /// If Sparkle showed it, it would wait for the app to come to the front and not ask us again by then.
    @Test func sparkleNeverShowsOrInstallsAnythingByItself() {
        for doing in [Doing.nothing, .working, .offline] {
            let updates = Updates(bundle: Bundle(for: ManualClock.self), clock: clock) { doing }
            for isInFocus in [true, false] {
                #expect(!updates.standardUserDriverShouldHandleShowingScheduledUpdate(.empty(), andInImmediateFocus: isInFocus))
            }
        }
    }

    @Test func whatACopyWithoutKeysCannotDo() {
        #expect(!Updates.isPossible(["CFBundleIdentifier": "inc.semafore.maximus.dev"]))
        #expect(!Updates.isPossible(["SUFeedURL": "https://example.com/a.xml", "SUPublicEDKey": ""]))
        #expect(!Updates.isPossible(["SUFeedURL": "http://example.com/a.xml", "SUPublicEDKey": "a2V5"]), "never without encryption")
        #expect(Updates.isPossible(["SUFeedURL": "https://example.com/a.xml", "SUPublicEDKey": "a2V5"]))
    }
}

@MainActor @Suite struct QuitTests {
    private final class Count { var given = 0 }
    private let clock = ManualClock()
    private let count = Count()
    private var updates: Updates {
        let updates = Updates(clock: clock) { .nothing }
        updates.giveSignIns = { [count] in count.given += 1 }
        return updates
    }

    @Test func theSignInsMoveOnlyWhenTheNextVersionStartsAtOnce() {
        let updates = updates
        updates.quit()
        #expect(count.given == 0, "an ordinary quit")
        updates.willRelaunch()
        clock.advance(by: 2000)
        updates.quit()
        #expect(count.given == 1)
    }

    /// The small keychain would be locked for good by the time the app opens again.
    @Test func anUpdateThatStoppedNeverCostsTheSignIns() {
        let stopped = updates
        stopped.willRelaunch()
        stopped.updateStopped()
        stopped.quit()
        let forgotten = updates
        forgotten.willRelaunch()
        clock.advance(by: 3_600_000)
        forgotten.quit()
        #expect(count.given == 0)
    }
}

/// With a keychain that is not there. scripts/tests/test_handover.py moves entries for real, in a home folder of its own.
@Suite struct HandoverTests {
    private struct NoKeychains: Keychains {
        func quietly<Result>(_ work: () -> Result) -> Result { work() }
        func make(_ file: URL) -> SecKeychain? { nil }
        func openUnlocked(_ file: URL) -> SecKeychain? { nil }
        func delete(_ file: URL) { try? FileManager.default.removeItem(at: file) }
    }
    private let folder = FileManager.default.temporaryDirectory.appending(path: "handover-\(UUID().uuidString)")

    @Test func aSmallKeychainThatCannotBeOpenedIsRemoved() throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let file = folder.appending(path: "Handover.keychain-db")
        try Data("nonsense".utf8).write(to: file)
        #expect(Handover(folder: folder, services: ["example.nobody"]).take(with: NoKeychains()) == 0)
        #expect(!FileManager.default.fileExists(atPath: file.path))
    }

    @Test func withNothingSavedNothingIsMade() {
        #expect(Handover(folder: folder, services: []).give(with: NoKeychains()) == 0)
        #expect(!FileManager.default.fileExists(atPath: folder.path))
    }

    @Test func aTrialCopyNeverTouchesTheFilesOfTheReleasedApp() {
        let folders = ["inc.semafore.maximus", "inc.semafore.maximus.dev"].map { Handover(ofApp: $0).folder.path }
        #expect(!folders[0].hasPrefix(folders[1] + "/") && !folders[1].hasPrefix(folders[0] + "/") && folders[0] != folders[1])
        for folder in folders { #expect(folder.contains("/Application Support/Maximus/")) }
    }

    private let sources = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "../../Sources").standardizedFileURL

    /// A name that is missing here would cost the person a sign-in or a key with every update.
    @Test func theAppPassesOnEverythingThatItSaves() throws {
        for (file, name) in [
            ("MaximusLink/Tokens.swift", "inc.semafore.maximus.server"), ("MaximusSignIn/KeychainKeys.swift", "inc.semafore.maximus.sign-in"),
            ("MaximusSignIn/AppKeys.swift", "inc.semafore.maximus.app-key"),
        ] {
            #expect(try String(contentsOf: sources.appending(path: file), encoding: .utf8).contains("\"\(name)\""))
            #expect(Handover.ofApp.services.contains(name))
        }
    }

    /// Also what somebody adds later and forgets above.
    @Test func noNameInTheSourcesIsMissing() throws {
        let files = try #require(FileManager.default.enumerator(at: sources, includingPropertiesForKeys: nil))
            .compactMap { $0 as? URL }.filter { $0.pathExtension == "swift" && $0.lastPathComponent != "Handover.swift" }
        let ours = #/"(inc\.semafore\.maximus\.[A-Za-z0-9._-]+)"/#
        let places = #/(?:kSecAttrService as String:|KeychainEntry\(\s*service:)\s*"([^"]*)"/#
        var used: Set<String> = []
        for file in files {
            let text = try String(contentsOf: file, encoding: .utf8)
            let names = text.matches(of: ours).map { String($0.1) }
            used.formUnion(names + text.matches(of: places).map { String($0.1) })
            // The file that only knows how to save an entry gets the name from another one.
            if text.contains("kSecAttrService") && file.lastPathComponent != "KeychainEntry.swift" {
                #expect(!names.isEmpty, "\(file.lastPathComponent) saves something under a name that does not begin like the others")
            }
        }
        #expect(used == Set(Handover.ofApp.services), "each name is used, and each used name is passed on")
    }
}
