import AppKit
import MaximusKit
import SwiftUI
import Testing

@testable import MaximusUI

/// The question, and long texts in the bar. No window is shown, and keys are handed to the window directly.
@MainActor @Suite(.serialized) struct LongTextTests {
    @MainActor private final class Card {
        let window: NSWindow
        private(set) var answers: [Bool] = []
        var host: NSView { window.contentView! }

        init(_ details: [Detail], canSayYes: Bool = true, keysAnswer: Bool = true, fieldHasFocus: Bool = true, lines: [Detail] = [Detail("With it", "taxes.pdf")]) {
            window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
            window.isReleasedWhenClosed = false
            let approval = Approval(id: "a", digest: "d", summary: "Send “Hi” to Mom?", lines: lines, details: details)
            let card = ApprovalCard(approval: approval, canSayYes: canSayYes, keysAnswer: keysAnswer, fieldHasFocus: fieldHasFocus) { [unowned self] in answers.append($0) }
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
        @discardableResult func press(_ key: String, code: UInt16, _ held: NSEvent.ModifierFlags = .command) -> Bool {
            let event = NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: held, timestamp: 0, windowNumber: window.windowNumber, context: nil,
                characters: key, charactersIgnoringModifiers: key, isARepeat: false, keyCode: code)!
            let isTaken = host.performKeyEquivalent(with: event)
            settle()
            return isTaken
        }
        func next() -> Bool { press("]", code: 30) }
        func previous() -> Bool { press("[", code: 33) }
        func details() -> Bool { press("i", code: 34) }
        func yes() -> Bool { press("\r", code: 36, []) }

        var isScrolling: Bool { Self.hasScroller(host) }
        private static func hasScroller(_ view: NSView) -> Bool { view is NSScrollView || view.subviews.contains(where: hasScroller) }
    }

    private func lines(_ count: Int) -> [Detail] { [Detail("Message", (1...count).map { "Line \($0)" }.joined(separator: "\n"))] }

    /// However much there is to read in the window.
    @Test(arguments: [3, 60, 200, 5000]) func yesWorksAtOnce(_ count: Int) {
        let card = Card(lines(count))
        #expect(!card.isScrolling && !card.next(), "no pages")
        #expect(card.yes() && card.answers == [true])
    }

    @Test func aLongWindowMakesNoLongerCard() {
        #expect(Card(lines(5000)).host.fittingSize.height == Card(lines(1)).host.fittingSize.height)
        #expect(Card(lines(1)).host.fittingSize.height < 130)
    }

    @Test func aPressThatWasMeantForSomethingElseIsNoYes() {
        let card = Card(lines(3), canSayYes: false)
        #expect(!card.yes() && card.answers.isEmpty)
    }

    /// Such as No, Stop or Details.
    @Test func returnOnAnotherButtonIsNoYes() {
        let card = Card(lines(3), fieldHasFocus: false)
        #expect(!card.yes() && card.answers.isEmpty)
    }

    @Test func aLineOfTheQuestionIsNeverCut() {
        let words = String(repeating: "garden-chairs-and-tables.pdf, ", count: 12)
        let height = { (count: Int) in Card([], lines: [Detail("With it", String(words.prefix(count * 30)))]).host.fittingSize.height }
        #expect(height(4) > height(1) && height(8) > height(4) && height(12) > height(8))
    }

    @Test func theDetailsOpenAndCloseAgain() {
        let card = Card(lines(200)), closed = card.host.fittingSize.height
        #expect(card.details() && card.isScrolling)
        #expect(card.next() && card.next() && !card.next() && card.previous())
        #expect(card.details() && !card.isScrolling && card.host.fittingSize.height == closed)
        #expect(card.answers.isEmpty)
    }

    /// Someone who writes in the field above uses the same keys.
    @Test func theKeysBelongToWhoeverIsWriting() {
        let card = Card(lines(200), keysAnswer: false)
        #expect(!card.yes() && !card.details() && !card.next() && card.answers.isEmpty)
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
            measure("details") { press("i", 34) }
            measure("next") { press("]", 30) }
            measure("answer") { say([["effect": "approval_hide", "approval": "a"], ["effect": "bar", "state": "idle", "text": answer]]) }
            try #require(model.session.reply == answer)
        }
        print(
            "STOP WAITS \(piece.debugDescription) \(shape):",
            times.sorted { $0.key < $1.key }.map { String(format: "%@ %.1f to %.1f ms", $0.key, $0.value.min()!, $0.value.max()!) }.joined(separator: ", "))
        #expect(isQuick, "\(times)")
    }
}
