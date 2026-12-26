import MaximusKit
import Observation
import Testing

@testable import MaximusApp

/// When the recogniser on this Mac runs. It takes memory, so only while somebody may speak. Nothing real is started here.
@MainActor struct HearingKeeperTests {
    @MainActor private final class Recogniser: Openable {
        var calls: [String] = []
        func open() { calls.append("open") }
        func close() { calls.append("close") }
    }
    private let recogniser = Recogniser(), files = FakeHearingFiles(.missing(left: 7, of: 7)), store = MemoryChoice()

    private func keeper() -> HearingKeeper { HearingKeeper(recogniser, files: files) { [store] in store.isOn } }
    private func settle() async { for _ in 0..<20 { await Task.yield() } }

    @Test func itStartsAsSoonAsTheFilesAreThere() async {
        let keeper = keeper()
        keeper.follow()
        #expect(recogniser.calls.isEmpty)
        files.state = .loading(done: 1, of: 7)
        await settle()
        #expect(recogniser.calls.isEmpty)
        files.state = .ready
        await settle()
        #expect(recogniser.calls == ["open"])
    }

    @Test func itRunsOnlyWhileTheMicrophoneIsWanted() async {
        files.state = .ready
        store.isOn = false
        let keeper = keeper()
        keeper.follow()
        #expect(recogniser.calls.isEmpty)
        store.isOn = true
        await settle()
        store.isOn = false
        await settle()
        #expect(recogniser.calls == ["open", "close"])
        store.isOn = true
        await settle()
        #expect(recogniser.calls == ["open", "close", "open"])
    }

    @Test func filesThatWereReplacedEndItUntilNewOnesAreThere() async {
        files.state = .ready
        let keeper = keeper()
        keeper.follow()
        files.state = .failed(.damaged, left: 7)
        await settle()
        #expect(recogniser.calls == ["open", "close"])
        files.state = .ready
        await settle()
        #expect(recogniser.calls == ["open", "close", "open"])
    }
}

@MainActor @Observable private final class MemoryChoice { var isOn = true }
