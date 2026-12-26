import ApplicationServices
import MaximusKit
import Testing

@testable import MaximusSystem

/// How often each question was asked, and how long the answers took together.
private final class Tally {
    private(set) var sums: [String: (count: Int, ms: Double)] = [:]

    func time<T>(_ name: String, _ work: () throws -> T) rethrows -> T {
        let began = ContinuousClock.now
        defer {
            let old = sums[name] ?? (0, 0)
            sums[name] = (old.count + 1, old.ms + (ContinuousClock.now - began) / .milliseconds(1))
        }
        return try work()
    }
}

/// A control of another app that notes each question. It asks many things at once where the app does, so the number of questions
/// is the same.
private final class TimedNode: AccessibleNode {
    private let node: any AccessibleNode, tally: Tally
    private var known: (any AccessibleNode)?

    init(_ node: any AccessibleNode, _ tally: Tally) { (self.node, self.tally) = (node, tally) }

    func read(_ name: String) throws -> Any? {
        guard KnownNode.names.contains(name) else { return wrap(try tally.time(name) { try node.read(name) }) }
        let known = known ?? tally.time("nine at once") { (node as? any AskableNode)?.asked(KnownNode.names) ?? node }
        self.known = known
        return wrap(try known.read(name))
    }

    private func wrap(_ value: Any?) -> Any? {
        if let one = value as? Element { return Element(TimedNode(one.node, tally)) }
        if let many = value as? [Element] { return many.map { Element(TimedNode($0.node, tally)) } }
        return value
    }

    var owner: Owner? { tally.time("whose it is") { node.owner } }
    var isSecureInputOn: Bool { tally.time("password entry") { node.isSecureInputOn } }
    var id: AnyHashable { node.id }
    func actions() throws -> [String] { try tally.time("actions") { try node.actions() } }
    func frame(of range: NSRange) throws -> CGRect? { try node.frame(of: range) }
    func characters(in range: NSRange) throws -> String? { try node.characters(in: range) }
    func shownCharacters() throws -> NSRange? { try node.shownCharacters() }
}

extension RealMarkTests {
    /// Where the time of a step's look at a button goes. It only measures: how long that may take is not decided here.
    @Test func whereTheTimeOfALookGoes() async throws {
        guard AXIsProcessTrusted() else { return print("REAL PARTS: this Mac does not let the test use Accessibility") }
        let other = try await things()
        defer { other.end() }
        other.tell("where")
        let save = try #require(Self.middle("button|Save|", try await other.hear("end")))
        let lines = await withCheckedContinuation { done in
            DispatchQueue(label: "maximus.test.parts", qos: .userInteractive).async { done.resume(returning: Self.parts(at: save)) }
        }
        for line in lines { print("REAL PARTS: \(line)") }
        #expect(lines.count > 5)
    }

    nonisolated private static func parts(at point: CGPoint) -> [String] {
        var lines: [String] = []
        func time<T>(_ name: String, _ work: () -> T) -> T {
            let began = ContinuousClock.now, result = work()
            lines.append(String(format: "%@: %.1f ms", name, (ContinuousClock.now - began) / .milliseconds(1)))
            return result
        }
        let finder = ControlFinder.real(isOwnKeyboard: { false })
        guard let element = time("find what is under the point", { finder.at(point) }), let window = element.window else { return lines }
        for _ in 0..<3 { _ = time("whole look", { AccessibilityReader.reading(of: element, isFocus: false, frontWindow: finder.frontWindow) }) }
        _ = time("the same without the window", { AccessibilityReader.reading(of: element, isFocus: false, use: .never, frontWindow: finder.frontWindow) })
        for limit in [WindowReader.longestLook, 60] {
            let look = time("the window alone, \(Int(limit)) s at most", { WindowReader.look(window, control: element, within: limit) })
            lines.append("that was \(look.parts) parts, \(look.end)")
        }
        _ = time("around the button alone", { try? ItemWords.around(element.control, until: .distantFuture, isHidden: { _ in false }) })
        let tally = Tally()
        let look = time("the window alone, each question timed", { WindowReader.look(Element(TimedNode(window.node, tally)), control: element, within: 60) })
        let sums = tally.sums.sorted { $0.value.ms > $1.value.ms }
        for (name, sum) in sums {
            lines.append(String(format: "%@: %d times, %.1f ms, %.3f ms each", name, sum.count, sum.ms, sum.ms / Double(sum.count)))
        }
        lines.append(String(format: "all questions: %.1f ms for %d parts", sums.reduce(0) { $0 + $1.value.ms }, look.parts))
        return lines + rows(window)
    }

    /// How much of each long list can be seen at all.
    nonisolated private static func rows(_ window: Element) -> [String] {
        var lines: [String] = [], waiting = [window]
        while let next = waiting.popLast() {
            let children = next.children
            guard ["AXTable", "AXOutline", "AXList"].contains(next.role) else {
                waiting += children
                continue
            }
            let (all, seen) = (next.value(kAXRowsAttribute) as? [Element], next.value(kAXVisibleRowsAttribute) as? [Element])
            lines.append("a list with \(all?.count ?? children.count) rows, of which \(seen.map { "\($0.count)" } ?? "an unknown number") can be seen")
        }
        return lines
    }
}
