import ApplicationServices
import Foundation
import MaximusKit
@testable import MaximusSystem
import Testing

private final class FocusAnswers: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    let readyAfter: Int
    init(_ readyAfter: Int) { self.readyAfter = readyAfter }
    var reads: Int { lock.withLock { count } }
    func next() -> Element? {
        lock.withLock {
            count += 1
            guard count > readyAfter else { return nil }
            return Element(FakeNode("AXTextField", [kAXTitleAttribute: "Title", kAXValueAttribute: "", kAXSubroleAttribute: "AXStandardTextField"]))
        }
    }
}

@MainActor struct FocusRetryTests {
    @Test func focusThatArrivesAfterTheClickIsReadBeforeTheCoreDecides() async {
        let answers = FocusAnswers(2)
        let finder = ControlFinder(isAllowed: { true }, at: { _ in nil }, focused: { answers.next() },
            focusedApp: { Owner(name: "Notes", bundle: "com.apple.Notes", isMaximus: false) }, frontWindow: { _ in nil })
        let reader = AccessibilityReader(hidden: HiddenApps([]), finder: finder) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
        let check = TargetCheck(id: "a", display: 1, point: nil, target: Target(label: "Title", role: "field"))
        let result = await withCheckedContinuation { done in reader.read(check) { done.resume(returning: $0) } }
        #expect(result.at.found)
        #expect(answers.reads == 3)
    }

    /// The core writes an empty target when text without one is coming. A key has none, and may go to no field at all.
    @Test func textWithoutATargetWaitsForTheFocusTooAndAKeyDoesNot() async throws {
        for (target, reads) in [(#"{"label":"","role":""}"#, 3), ("null", 1)] {
            let answers = FocusAnswers(2)
            let finder = ControlFinder(isAllowed: { true }, at: { _ in nil }, focused: { answers.next() },
                focusedApp: { nil }, frontWindow: { _ in nil })
            let reader = AccessibilityReader(hidden: HiddenApps([]), finder: finder) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
            let effect = try CoreEffect(try JSONValue(parsing: #"{"effect":"check_target","id":"a","display":1,"target":\#(target)}"#))
            guard case .checkTarget(let check) = effect else { throw ContractError.missing("check") }
            _ = await withCheckedContinuation { done in reader.read(check) { done.resume(returning: $0) } }
            #expect(answers.reads == reads, "\(target)")
        }
    }

    @Test func missingFocusHasABoundedReadBudget() async {
        let answers = FocusAnswers(100)
        let finder = ControlFinder(isAllowed: { true }, at: { _ in nil }, focused: { answers.next() },
            focusedApp: { nil }, frontWindow: { _ in nil })
        let reader = AccessibilityReader(hidden: HiddenApps([]), finder: finder) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
        let check = TargetCheck(id: "a", display: 1, point: nil, target: Target(label: "Title", role: "field"))
        let result = await withCheckedContinuation { done in reader.read(check) { done.resume(returning: $0) } }
        #expect(!result.at.found)
        #expect(answers.reads == 6)
    }
}
