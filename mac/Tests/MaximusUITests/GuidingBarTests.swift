import MaximusKit
import SwiftUI
import Testing

@testable import MaximusUI

/// The bar while the server only shows, helps or watches.
@MainActor struct GuidingBarTests {
    private func settle(_ view: NSView) {
        for _ in 0..<3 {
            view.setFrameSize(view.fittingSize)
            view.layoutSubtreeIfNeeded()
            RunLoop.main.run(until: Date().addingTimeInterval(0.03))
        }
    }

    /// Whoever cannot see the bar has to hear when it is their turn, and only once.
    @Test func whatThePersonIsToDoIsReadAloud() {
        let (model, link, _) = Snapshots.pretendServer()
        var heard: [String] = []
        model.announce = { heard.append($0) }
        let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        let view = NSHostingView(rootView: BarView(model: model))
        window.contentView = view
        settle(view)
        model.session.submit("Help me add a chart")
        for _ in 0..<2 {
            Snapshots.guide(link, "help", title: "Waiting: the menu is open")
            settle(view)
        }
        #expect(heard.count { $0 == "Your turn: the menu is open" } == 1, "\(heard)")
        Snapshots.guide(link, "watch", title: "Waiting: the chart is there")
        settle(view)
        #expect(heard.last == "Watching for: the chart is there")
    }

    @Test func eachModeHasItsMessageAndNoNewButton() {
        let said = Snapshots.modes.map { Snapshots.guided($0.mode, title: $0.title, saying: $0.said).session.words }
        #expect(said.map(\.headline) == ["Showing you where…", "Your turn: Click Insert at the top", "Finding your next step…", "Watching for: the download is finished"])
        #expect(said.allSatisfy { $0.buttons == [.talk, .stop] && $0.state == "Working" })
    }
}
