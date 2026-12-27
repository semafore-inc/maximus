import Foundation
import MaximusKit
import Testing

@testable import MaximusUI

/// What the bar shows of a line that was saved for good. Nobody was asked about it, so it has to be there to be seen.
@MainActor struct MemoryNoticeTests {
    private let core = Snapshots.Keeping(), model: AppModel, link: Snapshots.NoLink, clock: ManualClock
    private var session: Session { model.session }

    init() {
        (model, link, clock) = Snapshots.pretendServer(core: core, memory: Memory(Snapshots.FakeLines()))
    }

    @Test func aLineIsSavedAndShownWithoutAQuestion() {
        link.onEvent?(.keep([:]))
        #expect(session.approval == nil)
        #expect(session.remembered.map(\.words) == ["Remembered: Mom is Mama in WhatsApp"])
        #expect(model.memory?.lines == ["Mom is Mama in WhatsApp"])
    }

    @Test func deletingItInSettingsReachesTheBarAndTheCore() {
        link.onEvent?(.keep([:]))
        session.forgot(model.memory?.remove("Mom is Mama in WhatsApp") ?? [])
        #expect(session.remembered.isEmpty && core.events.last?.contains(#""event":"kept""#) == true)
    }
}
