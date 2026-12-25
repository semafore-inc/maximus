import AppKit
import MaximusKit
import SwiftUI
import Testing

@testable import MaximusUI

/// Long texts in the bar. No window is shown, and keys are handed to the window directly.
@MainActor @Suite(.serialized) struct LongTextTests {
    @MainActor private final class Card {
        let window: NSWindow
        private(set) var seen = 0
        var host: NSView { window.contentView! }

        init(_ details: [Detail], keysAnswer: Bool = true) {
            window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
            window.isReleasedWhenClosed = false
            var card = ApprovalCard(approval: Approval(id: "a", digest: "d", summary: "Send?", details: details), keysAnswer: keysAnswer) { _ in }
            card.onEnd = { [unowned self] in seen += 1 }
            window.contentView = NSHostingView(rootView: card.frame(width: 400))
            settle()
        }

        func settle() {
            for _ in 0..<3 {
                host.setFrameSize(host.fittingSize)
                host.layoutSubtreeIfNeeded()
                RunLoop.main.run(until: Date().addingTimeInterval(0.03))
            }
        }

        /// Returns whether a button took it.
        @discardableResult func press(_ key: String, code: UInt16) -> Bool {
            let event = NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: .command, timestamp: 0, windowNumber: window.windowNumber, context: nil,
                characters: key, charactersIgnoringModifiers: key, isARepeat: false, keyCode: code)!
            let isTaken = host.performKeyEquivalent(with: event)
            settle()
            return isTaken
        }
        func next() -> Bool { press("]", code: 30) }
        func previous() -> Bool { press("[", code: 33) }
        func end() -> Bool { press(String(UnicodeScalar(NSDownArrowFunctionKey)!), code: 125) }

        var scroll: NSScrollView? { Self.scroller(in: host) }
        private static func scroller(in view: NSView) -> NSScrollView? {
            (view as? NSScrollView) ?? view.subviews.lazy.compactMap { scroller(in: $0) }.first
        }
        func scrollToEnd() throws {
            let scroll = try #require(scroll), page = try #require(scroll.documentView)
            scroll.contentView.scroll(to: NSPoint(x: 0, y: page.frame.height - scroll.contentView.bounds.height))
            scroll.reflectScrolledClipView(scroll.contentView)
            settle()
        }
    }

    private func lines(_ count: Int) -> [Detail] { [Detail("Message", (1...count).map { "Line \($0)" }.joined(separator: "\n"))] }

    @Test func aShortMessageCanBeApprovedAtOnce() { #expect(Card(lines(3)).seen == 1) }

    @Test func aLongMessageHasToBeSeenToItsEnd() throws {
        let card = Card(lines(60))
        #expect(card.seen == 0, "most of it is still out of sight")
        #expect(!card.next(), "it has only one part")
        try card.scrollToEnd()
        #expect(card.seen == 1)
    }

    /// The end of a part is not the end.
    @Test func aMessageInPartsHasToBeSeenToTheEndOfTheLastOne() throws {
        let details = lines(200)
        let count = Approval(id: "a", digest: "d", summary: "", details: details).parts.count
        try #require(count == 3)
        let card = Card(details)
        for part in 1...count {
            #expect(card.seen == 0, "part \(part) has only begun")
            try card.scrollToEnd()
            #expect(card.seen == (part == count ? 1 : 0), "the end of part \(part)")
            #expect(card.next() == (part < count))
        }
        #expect(card.previous() && card.previous() && !card.previous())
        #expect(card.seen == 1, "going back takes nothing away")
    }

    /// Short parts are in view as a whole, also right after a change of part.
    @Test func theEndOfAnEarlierPartNeverCounts() throws {
        let rows = (0..<56).map { Detail("\($0)", "") } + [Detail("Message", String(repeating: "a\n", count: 120))]
        let card = Card(rows)
        let count = Approval(id: "a", digest: "d", summary: "", details: rows).parts.count
        try #require(count >= 3)
        for part in 2...count {
            #expect(card.next())
            #expect(card.seen == 0, "part \(part)")
        }
        try card.scrollToEnd()
        #expect(card.seen == 1)
    }

    /// Someone who writes in the field above moves the cursor with the same keys. That must not count as reading.
    @Test func theKeysBelongToWhoeverIsWriting() throws {
        let card = Card(lines(200), keysAnswer: false)
        #expect(!card.end() && !card.next() && card.seen == 0)
    }

    @Test(arguments: [60, 200, 5000]) func thereIsAWayStraightToTheEnd(_ count: Int) {
        let card = Card(lines(count))
        #expect(card.seen == 0 && card.end() && card.seen == 1)
        #expect(!card.end(), "the button is gone")
    }

    // MARK: Stop

    /// A core that only passes on what a test wants to see.
    private final class Script: Core {
        var next = "[]"
        func handle(_ eventJSON: String, nowMs: UInt64) -> String {
            defer { next = "[]" }
            return next
        }
    }

    /// How long this thread has worked, whatever else the Mac is doing.
    static func cpuMs() -> Double { Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)) / 1_000_000 }
    nonisolated static let worst = ["All of this is one text. ", "\n", "a\n", "aב", "مرحبا ", "नमस्ते ", "\u{FDFD}", "👨‍👩‍👧‍👦", "漢字"]
    enum Shape: CaseIterable { case oneText, longName, manyRows }

    private func details(_ text: String, _ shape: Shape) -> [Detail] {
        switch shape {
        case .oneText: [Detail("Text", text)]
        case .longName: [Detail(text, "Yes")]
        case .manyRows:
            stride(from: 0, to: 200, by: 1).map { number in Detail("\(number)", String(text.dropFirst(number * 20).prefix(20))) }
        }
    }

    /// Stop waits for the main thread, so nothing there may take 50 ms. The time that the thread itself worked is measured,
    /// because the Mac may be busy with something else. That still makes the same work slower, by up to three times on a
    /// shared Mac, but never faster. So the best round is the closest to what the app needs, and a busy Mac gets more rounds.
    @Test(arguments: worst, Shape.allCases) func stopNeverWaitsForALongText(_ piece: String, _ shape: Shape) throws {
        var times: [String: [Double]] = [:]
        var isQuick: Bool { times.count == 4 && times.values.allSatisfy { $0.count >= 5 && $0.min()! < 50 } }
        for round in 0..<40 where !isQuick {
            // Never the same one twice, because macOS remembers how it laid out a text.
            let text = "\(round)" + String(repeating: piece, count: 20_000 / piece.unicodeScalars.count)
            let answer = String(String.UnicodeScalarView(text.unicodeScalars.prefix(2000)))
            let details = details(text, shape)
            let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
            window.isReleasedWhenClosed = false
            let core = Script()
            let (model, link, _) = Snapshots.pretendServer(core: core)
            let host = NSHostingView(rootView: BarRoot(model: model))
            window.contentView = host
            func settle() {
                host.setFrameSize(host.fittingSize)
                host.layoutSubtreeIfNeeded()
                RunLoop.main.run(until: Date())
                host.layoutSubtreeIfNeeded()
                host.displayIfNeeded()
            }
            func measure(_ name: String, _ change: () -> Void) {
                let start = Self.cpuMs()
                change()
                settle()
                // Fonts are loaded only once, and the first time does not count.
                if round > 0 { times[name, default: []].append(Self.cpuMs() - start) }
            }
            func press(_ key: String, _ code: UInt16) {
                let event = NSEvent.keyEvent(
                    with: .keyDown, location: .zero, modifierFlags: .command, timestamp: 0, windowNumber: 0, context: nil,
                    characters: key, charactersIgnoringModifiers: key, isARepeat: false, keyCode: code)!
                #expect(host.performKeyEquivalent(with: event))
            }
            func say(_ effects: [[String: Any]]) {
                core.next = String(decoding: try! JSONSerialization.data(withJSONObject: effects), as: UTF8.self)
                link.onEvent?(.say([:]))
            }
            settle()
            let question = Approval(id: "a", digest: "d", summary: "Send?", details: details)
            measure("question") {
                say([
                    ["effect": "bar", "state": "review", "text": "Send?"],
                    [
                        "effect": "approval_show", "approval": "a", "digest": "d", "summary": "Send?",
                        "details": details.map { ["name": $0.name, "value": $0.value] },
                    ],
                ])
            }
            try #require(model.session.approval == question)
            measure("next") { press("]", 30) }
            measure("end") { press(String(UnicodeScalar(NSDownArrowFunctionKey)!), 125) }
            measure("answer") { say([["effect": "approval_hide", "approval": "a"], ["effect": "bar", "state": "idle", "text": answer]]) }
            try #require(model.session.reply == answer)
        }
        print(
            "STOP WAITS \(piece.debugDescription) \(shape):",
            times.sorted { $0.key < $1.key }.map { String(format: "%@ %.1f to %.1f ms", $0.key, $0.value.min()!, $0.value.max()!) }.joined(separator: ", "))
        #expect(isQuick, "\(times)")
    }
}
