import ApplicationServices
import Foundation
import MaximusKit
import Testing

@testable import MaximusSystem

/// How often a list is whole, counted over made-up screens that are laid out like common apps. What real apps answer can only
/// be counted by the person: see "Count the controls" in Settings.
struct ControlCountTests {
    private static let front = CGRect(x: 0, y: 30, width: 800, height: 900)

    private static func part(_ role: String, _ x: Int, _ y: Int, _ width: Int, _ height: Int, _ name: String? = nil, _ parts: [FakeNode] = [], _ more: [String: Any] = [:]) -> FakeNode {
        MadeUpScreen.part(role, CGRect(x: x, y: y, width: width, height: height), parts, name: name, more)
    }
    private static func words(_ text: String, _ x: Int, _ y: Int, _ width: Int = 200) -> FakeNode {
        part("AXStaticText", x, y, width, 16, nil, [], [kAXValueAttribute: text])
    }
    private static func rows(_ count: Int, _ x: Int, _ y: Int, _ width: Int) -> [FakeNode] {
        (0..<count).map { row in part("AXRow", x, y + 30 * row, width, 30, nil, [part("AXCell", x, y + 30 * row, width, 30, nil, [words("Row \(row)", x, y + 30 * row)])]) }
    }
    private static func bar(_ names: [String]) -> FakeNode {
        part("AXToolbar", 0, 30, 800, 50, nil, names.enumerated().map { part("AXButton", 10 + 60 * $0, 40, 50, 30, $1) })
    }

    /// What is in the window in front, and whether a list of the whole screen can be whole.
    private static let scenes: [(name: String, isWhole: Bool, parts: @Sendable () -> [FakeNode])] = [
        ("mail", true, {
            [
                bar(["Reply", "Archive", "Delete"]), part("AXScrollArea", 0, 80, 300, 850, nil, [part("AXTable", 0, 80, 300, 15_000, nil, rows(500, 0, 80, 300))]),
                part("AXScrollArea", 300, 80, 500, 850, nil, [part("AXWebArea", 300, 80, 500, 850, nil, [words("Hello", 310, 100), part("AXLink", 310, 130, 80, 16, "The plan")])]),
            ]
        }),
        ("settings", true, {
            [part("AXOutline", 0, 80, 200, 800, nil, rows(20, 0, 80, 200)), part("AXGroup", 200, 80, 600, 800, nil, [part("AXCheckBox", 220, 100, 100, 20, "Sound"), part("AXSlider", 220, 140, 200, 20, "Volume")])]
        }),
        ("text editor", true, { [bar(["Bold"]), part("AXScrollArea", 0, 80, 800, 850, nil, [part("AXTextArea", 0, 80, 800, 850, nil, [], [kAXValueAttribute: "A letter"])])] }),
        ("form on a page", true, {
            [bar(["Back"]), part("AXWebArea", 0, 80, 800, 850, nil, [part("AXTextField", 20, 100, 300, 24, "Name"), part("AXButton", 20, 140, 100, 24, "Send"), part("AXGroup", 20, 200, 90, 90)])]
        }),
        ("page with an open box", true, {
            [part("AXWebArea", 0, 80, 800, 850, nil, [part("AXLink", 20, 300, 100, 20, "Behind"), part("AXGroup", 0, 250, 700, 300, nil, [part("AXButton", 500, 500, 100, 24, "Agree")])])]
        }),
        ("small question", true, { [words("Delete this?", 20, 100), part("AXButton", 20, 140, 100, 24, "Delete"), part("AXButton", 140, 140, 100, 24, "Cancel")] }),
        ("drawing app", false, { [bar(["Pen"]), part("AXGroup", 0, 80, 800, 850, "Canvas")] }),
        ("page that is one picture", false, { [bar(["Back"]), part("AXWebArea", 0, 80, 800, 850, nil, [part("AXImage", 0, 80, 800, 850)])] }),
        ("app that tells nothing", false, { [part("AXGroup", 0, 30, 800, 900)] }),
        ("sign-in", false, { [part("AXTextField", 20, 100, 200, 24, "Password", [], [kAXSubroleAttribute: "AXSecureTextField"]), part("AXButton", 20, 140, 100, 24, "Sign in")] }),
        ("sheet of numbers", false, { [part("AXTable", 0, 80, 800, 800, nil, (0..<400).map { part("AXCell", 40 * ($0 % 20), 80 + 40 * ($0 / 20), 40, 40) })] }),
        ("app that hangs", false, {
            let hung = part("AXGroup", 0, 80, 800, 850)
            hung.silent = [kAXChildrenAttribute]
            return [bar(["Save"]), hung]
        }),
    ]

    @Test func mostCommonScreensGiveAWholeList() {
        var whole = 0
        for scene in Self.scenes {
            let world = MadeUpScreen()
            world.menuBar(10, ["File", "Edit", "View"])
            world.dock(["Mail", "Notes", "Music"])
            world.window(10, Self.front, scene.parts())
            world.window(11, CGRect(x: 700, y: 200, width: 300, height: 500), [Self.part("AXButton", 850, 300, 80, 20, "Beside"), Self.part("AXButton", 710, 300, 60, 20, "Behind")])
            world.desktop([])
            let labels = world.labels()
            #expect((labels != nil) == scene.isWhole, "\(scene.name): \(String(describing: world.gap))")
            #expect(labels?.contains("Beside") ?? true && labels?.contains("Behind") != true, "\(scene.name)")
            whole += labels == nil ? 0 : 1
        }
        print("Whole lists on made-up screens: \(whole) of \(Self.scenes.count)")
        #expect(whole == 6 && Self.scenes.count == 12)
    }
}
