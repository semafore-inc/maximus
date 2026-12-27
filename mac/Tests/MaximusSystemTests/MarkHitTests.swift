import ApplicationServices
import MaximusKit
import Testing

@testable import MaximusSystem
@testable import MaximusUI

/// How many marks sit on the control that is meant, with places that models really gave for pictures of made-up screens.
/// It goes from the server's action to the pixels, once without the look for the control and once with it.
@MainActor @Suite(.serialized) struct MarkHitTests {
    struct Control {
        let role: String, name: String, frame: CGRect
    }
    struct Answer {
        let model: Int, screen: Int, name: String, point: ScreenPoint
    }
    struct Recorded {
        let screens: [[Control]]
        let answers: [Answer]

        init() throws {
            let file = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "marks.json")
            let all = try JSONDecoder().decode(JSONValue.self, from: Data(contentsOf: file))
            func numbers(_ values: ArraySlice<JSONValue>) -> [Double] { values.compactMap(\.number) }
            screens = (all["screens"]?.array ?? []).map { screen in
                (screen.array ?? []).compactMap { control in
                    guard let parts = control.array, let role = parts[0].string, let name = parts[1].string else { return nil }
                    let place = numbers(parts[2...])
                    return Control(role: role, name: name, frame: CGRect(x: place[0], y: place[1], width: place[2], height: place[3]))
                }
            }
            answers = (all["answers"]?.array ?? []).compactMap { answer in
                guard let parts = answer.array, let model = parts[0].int, let screen = parts[1].int, let name = parts[2].string else { return nil }
                let place = numbers(parts[3...])
                return Answer(model: model, screen: screen, name: name, point: ScreenPoint(x: place[0], y: place[1]))
            }
        }
    }

    struct Count: CustomStringConvertible {
        var hits = 0, whole = 0, all = 0
        var waits: [Double] = []
        var description: String {
            let sorted = waits.sorted()
            let times = sorted.isEmpty ? "" : String(format: ", %.1f ms in the middle and %.1f at most", sorted[sorted.count / 2], sorted[sorted.count - 1])
            return "\(hits) of \(all) on the control, \(whole) around all of it\(times)"
        }
    }

    private static let roles = ["button": "AXButton", "checkbox": "AXCheckBox", "field": "AXTextField", "cell": "AXCell", "row": "AXRow"]

    /// The screen as an app describes it to Accessibility. Cells and rows have no name of their own there, only words inside.
    /// - Parameter silent: one of so many controls is missing in the description, as in apps that say little.
    private func made(_ controls: [Control], in area: CGRect, silent: Int?) -> MadeUpScreen {
        let parts = controls.enumerated().compactMap { index, control -> FakeNode? in
            if let silent, index % silent == 0 { return nil }
            let frame = Self.real(control.frame, in: area)
            guard let role = Self.roles[control.role] else { return MadeUpScreen.part("AXStaticText", frame, [], [kAXValueAttribute: control.name]) }
            guard ["AXCell", "AXRow"].contains(role) else { return MadeUpScreen.part(role, frame, name: control.name) }
            let words = CGRect(x: frame.minX + 4, y: frame.minY + 2, width: frame.width / 2, height: max(4, frame.height - 4))
            return MadeUpScreen.part(role, frame, [MadeUpScreen.part("AXStaticText", words, [], [kAXValueAttribute: control.name])])
        }
        let made = MadeUpScreen()
        made.window(10, area, parts, isFull: false)
        return made
    }

    private static func real(_ frame: CGRect, in area: CGRect) -> CGRect {
        CGRect(
            x: area.minX + frame.minX / 1000 * area.width, y: area.minY + frame.minY / 1000 * area.height, width: frame.width / 1000 * area.width,
            height: frame.height / 1000 * area.height)
    }

    private struct Screen {
        let size: CGSize, scale: CGFloat
        var area: CGRect { CGRect(origin: .zero, size: size) }
        /// The picture for the model was smaller than either.
        static let both = [Screen(size: CGSize(width: 1440, height: 900), scale: 1), Screen(size: CGSize(width: 1512, height: 982), scale: 2)]
    }

    /// - Parameter looks: also at the pixels, on two kinds of display in turn.
    /// - Returns: the count for each model.
    private func measure(_ recorded: Recorded, snaps: Bool, silent: Int? = nil, looks: Bool = true) async throws -> [Int: Count] {
        var counts: [Int: Count] = [:]
        for (index, controls) in recorded.screens.enumerated() {
            for (turn, screen) in Screen.both.enumerated() {
                let rig = MarkRig(made(controls, in: screen.area, silent: silent), area: screen.area, snaps: snaps)
                for (number, answer) in recorded.answers.enumerated() where answer.screen == index && number % 2 == turn {
                    let control = try #require(controls.first { $0.name == answer.name })
                    let began = ContinuousClock.now
                    rig.point(answer.point.x, answer.point.y, answer.name, id: "m\(number)")
                    #expect(await rig.wait { rig.mark != nil && (!snaps || rig.mark?.place != nil) })
                    let took = (ContinuousClock.now - began) / .milliseconds(1)
                    let mark = try #require(rig.mark)
                    let middle = DisplaySpace.point(mark.frame?.middle ?? answer.point, on: screen.area), target = Self.real(control.frame, in: screen.area)
                    var count = counts[answer.model] ?? Count()
                    count.all += 1
                    if target.contains(middle) { count.hits += 1 }
                    if looks {
                        let ring = try #require(try rig.picture(screen.size, scale: screen.scale).ring(around: middle), "\(answer)")
                        #expect(ring.insetBy(dx: -1, dy: -1).contains(middle))
                        // Half of a pixel is lost at each side, and a little at the edge of the display.
                        let shown = target.intersection(screen.area.insetBy(dx: 4, dy: 4))
                        if ring.insetBy(dx: -1, dy: -1).contains(shown), ring.width < target.width + 24, ring.height < target.height + 24 { count.whole += 1 }
                    }
                    count.waits.append(took)
                    counts[answer.model] = count
                    rig.session.clearDrawings()
                }
            }
        }
        return counts
    }

    @Test func marksSitOnTheControl() async throws {
        let recorded = try Recorded()
        #expect(recorded.answers.count == 260)
        let before = try await measure(recorded, snaps: false)
        let after = try await measure(recorded, snaps: true)
        let sparse = try await measure(recorded, snaps: true, silent: 3, looks: false)
        for model in after.keys.sorted() {
            print("MARKS of model \(model), before: \(before[model] ?? Count())")
            print("MARKS of model \(model), after: \(after[model] ?? Count())")
            print("MARKS of model \(model), every third control unknown: \(sparse[model]?.hits ?? 0) of 65 on the control")
        }
        for (model, count) in after {
            let old = try #require(before[model])
            #expect(old.all == 65 && count.all == 65)
            #expect(count.hits == 65 && count.whole == 65, "model \(model): \(count)")
            // Where the app says nothing about a control, the mark must not jump to another one.
            #expect((sparse[model]?.hits ?? 0) >= old.hits, "model \(model)")
        }
    }

    /// Nothing moves or changes here, so whatever is marked stays marked. Each look for it counts the silences of its app.
    @Test func marksStayWhileNothingChanges() async throws {
        let recorded = try Recorded(), area = Screen.both[0].area
        for (index, controls) in recorded.screens.enumerated() {
            let rig = MarkRig(made(controls, in: area, silent: nil), area: area)
            for (number, answer) in recorded.answers.enumerated() where answer.screen == index {
                let id = "s\(number)"
                rig.point(answer.point.x, answer.point.y, answer.name, id: id)
                try #require(await rig.wait { rig.mark?.place != nil }, "\(answer.name)")
                let found = rig.mark?.place
                for _ in 0..<(MarkFinder.mostSilences + 1) {
                    let now = await withCheckedContinuation { done in rig.finder.follow([id]) { done.resume(returning: $0[id]) } }
                    try #require(now == found, "\(answer.name) on screen \(index)")
                }
                rig.session.clearDrawings()
            }
        }
    }
}
