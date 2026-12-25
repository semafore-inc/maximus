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

    /// Lines of words, as wide as given, with a small space between them.
    private static func text(_ lines: Int, _ x: Int, _ y: Int, _ width: Int) -> [FakeNode] { (0..<lines).map { words("Line \($0)", x, y + 22 * $0, width) } }
    private static func page(_ x: Int, _ y: Int, _ width: Int, _ height: Int, _ parts: [FakeNode]) -> FakeNode { part("AXWebArea", x, y, width, height, nil, parts) }

    private struct Scene: Sendable {
        let name: String
        /// The app tells everything that can be seen, so a person would call the list whole.
        let tellsAll: Bool
        let isListed: Bool
        var size = ControlCountTests.front
        let parts: @Sendable () -> [FakeNode]
    }

    /// Windows of apps that tell all they show.
    private static let honest = [
        Scene(name: "mail with a long message", tellsAll: true, isListed: true) {
            [bar(["Reply", "Archive", "Delete"]), part("AXScrollArea", 0, 80, 300, 850, nil, [part("AXTable", 0, 80, 300, 15_000, nil, rows(500, 0, 80, 300))]), page(300, 80, 500, 850, text(30, 320, 100, 440))]
        },
        Scene(name: "mail with two lines", tellsAll: true, isListed: false) {
            [
                bar(["Reply", "Archive", "Delete"]), part("AXScrollArea", 0, 80, 300, 850, nil, [part("AXTable", 0, 80, 300, 15_000, nil, rows(500, 0, 80, 300))]),
                part("AXScrollArea", 300, 80, 500, 850, nil, [page(300, 80, 500, 850, [words("Hello", 310, 100), part("AXLink", 310, 130, 80, 16, "The plan")])]),
            ]
        },
        Scene(name: "settings with two rows", tellsAll: true, isListed: false) {
            [part("AXOutline", 0, 80, 200, 800, nil, rows(20, 0, 80, 200)), part("AXGroup", 200, 80, 600, 800, nil, [part("AXCheckBox", 220, 100, 100, 20, "Sound"), part("AXSlider", 220, 140, 200, 20, "Volume")])]
        },
        Scene(name: "settings with many rows", tellsAll: true, isListed: false) {
            [
                part("AXOutline", 0, 80, 200, 850, nil, rows(28, 0, 80, 200)),
                part("AXScrollArea", 200, 80, 600, 850, nil, (0..<19).flatMap { [words("Choice \($0)", 220, 100 + 44 * $0), part("AXSwitch", 740, 100 + 44 * $0, 40, 20, "Choice \($0)")] }),
            ]
        },
        Scene(name: "text editor", tellsAll: true, isListed: true) { [bar(["Bold"]), part("AXScrollArea", 0, 80, 800, 850, nil, [part("AXTextArea", 0, 80, 800, 850, nil, [], [kAXValueAttribute: "A letter"])])] },
        Scene(name: "form on a page", tellsAll: true, isListed: false) {
            [bar(["Back"]), page(0, 80, 800, 850, [part("AXTextField", 20, 100, 300, 24, "Name"), part("AXButton", 20, 140, 100, 24, "Send"), part("AXGroup", 20, 200, 90, 90)])]
        },
        Scene(name: "article with margins", tellsAll: true, isListed: true) { [bar(["Back"]), page(0, 80, 800, 850, text(38, 110, 90, 580))] },
        Scene(name: "search results", tellsAll: true, isListed: true) {
            [bar(["Back"]), page(0, 80, 800, 850, (0..<8).flatMap { [part("AXLink", 60, 100 + 100 * $0, 400, 20, "Result \($0)")] + text(2, 60, 124 + 100 * $0, 560) })]
        },
        Scene(name: "shop", tellsAll: true, isListed: true) {
            [
                page(0, 30, 800, 900, (0..<12).flatMap { number -> [FakeNode] in
                    let x = 20 + 195 * (number % 4), y = 60 + 290 * (number / 4)
                    return [part("AXImage", x, y, 170, 200, "Shoe \(number)"), part("AXButton", x, y + 220, 170, 24, "Buy \(number)")]
                })
            ]
        },
        Scene(name: "chat", tellsAll: true, isListed: true) {
            [
                part("AXTable", 0, 80, 250, 850, nil, rows(28, 0, 80, 250)), part("AXTextArea", 260, 890, 500, 30, "Message"),
                part("AXScrollArea", 250, 80, 550, 800, nil, (0..<13).map { words("Message \($0)", $0 % 2 == 0 ? 260 : 450, 90 + 60 * $0, 330) }),
            ]
        },
        Scene(name: "files as a list", tellsAll: true, isListed: true) { [bar(["Back"]), part("AXOutline", 0, 80, 180, 850, nil, rows(10, 0, 80, 180)), part("AXTable", 180, 80, 620, 850, nil, rows(6, 180, 80, 620))] },
        Scene(name: "files as icons", tellsAll: true, isListed: true) {
            [bar(["Back"]), part("AXOutline", 0, 80, 180, 850, nil, rows(10, 0, 80, 180)), part("AXList", 180, 80, 620, 850, nil, (0..<4).map { part("AXImage", 200 + 110 * $0, 100, 80, 80, "File \($0)") })]
        },
        Scene(name: "code editor", tellsAll: true, isListed: true) {
            [part("AXOutline", 0, 80, 200, 850, nil, rows(25, 0, 80, 200)), part("AXTextArea", 200, 80, 600, 600, "Editor"), part("AXTextArea", 200, 690, 600, 240, "Terminal")]
        },
        Scene(name: "week in a calendar", tellsAll: true, isListed: false) {
            [bar(["Today"]), part("AXGroup", 0, 80, 800, 850, nil, (0..<7).map { part("AXButton", 10 + 112 * $0, 200 + 90 * ($0 % 3), 100, 60, "Event \($0)") })]
        },
        Scene(name: "page with an open box", tellsAll: true, isListed: false) {
            [page(0, 80, 800, 850, [part("AXLink", 20, 300, 100, 20, "Behind"), part("AXGroup", 0, 250, 700, 300, nil, [part("AXButton", 500, 500, 100, 24, "Agree")])])]
        },
        Scene(name: "small question", tellsAll: true, isListed: true, size: CGRect(x: 0, y: 30, width: 300, height: 160)) {
            [words("Delete this?", 20, 100), part("AXButton", 20, 140, 100, 24, "Delete"), part("AXButton", 140, 140, 100, 24, "Cancel")]
        },
        Scene(name: "small settings", tellsAll: true, isListed: false, size: CGRect(x: 0, y: 30, width: 450, height: 300)) {
            (0..<8).map { part("AXCheckBox", 20, 70 + 30 * $0, 260, 20, "Choice \($0)") }
        },
    ]

    /// Something shows that no app tells, or that no list may name.
    private static let gaps = [
        Scene(name: "drawing area without a word", tellsAll: false, isListed: false) { [bar(["Pen"])] },
        Scene(name: "drawing area between panels", tellsAll: false, isListed: false) {
            [bar(["Pen"]), part("AXOutline", 0, 80, 180, 850, nil, rows(28, 0, 80, 180)), part("AXTable", 600, 80, 200, 850, nil, rows(28, 600, 80, 200))]
        },
        Scene(name: "drawing area below half a page", tellsAll: false, isListed: false) { [bar(["Pen"]), page(0, 80, 800, 850, text(18, 10, 90, 780))] },
        Scene(name: "page of which little has loaded", tellsAll: false, isListed: false) { [bar(["Back"]), page(0, 80, 800, 850, [part("AXLink", 10, 90, 100, 20, "Skip")])] },
        Scene(name: "small page of which little has loaded", tellsAll: false, isListed: false) {
            [part("AXTable", 0, 80, 500, 850, nil, rows(28, 0, 80, 500)), page(500, 80, 300, 300, [part("AXLink", 510, 90, 100, 20, "Skip")]), part("AXTable", 500, 380, 300, 550, nil, rows(18, 500, 380, 300))]
        },
        Scene(name: "page in one large button", tellsAll: false, isListed: false) {
            let all = part("AXGroup", 0, 80, 800, 850, nil, [words("Loading", 10, 90)])
            all.can = [kAXPressAction]
            return [bar(["Back"]), page(0, 80, 800, 850, [all])]
        },
        Scene(name: "side that only says that it is a list", tellsAll: false, isListed: false) { [part("AXOutline", 0, 30, 180, 900), part("AXTextArea", 180, 30, 620, 900, "Letter")] },
        Scene(name: "grid that only names its columns", tellsAll: false, isListed: false) {
            let columns = part("AXGroup", 0, 80, 800, 24, nil, [part("AXButton", 0, 80, 400, 24, "Name"), part("AXButton", 400, 80, 400, 24, "Size")])
            return [bar(["Back"]), part("AXTable", 0, 80, 800, 850, nil, [columns], [kAXHeaderAttribute: Element(columns)])]
        },
        Scene(name: "bar that only says that it is one", tellsAll: false, isListed: false) { [part("AXToolbar", 0, 30, 800, 60), part("AXTextArea", 0, 90, 800, 840, "Letter")] },
        Scene(name: "drawing app", tellsAll: false, isListed: false) { [bar(["Pen"]), part("AXGroup", 0, 80, 800, 850, "Canvas")] },
        Scene(name: "page that is one picture", tellsAll: false, isListed: false) { [bar(["Back"]), page(0, 80, 800, 850, [part("AXImage", 0, 80, 800, 850)])] },
        Scene(name: "app that tells nothing", tellsAll: false, isListed: false) { [part("AXGroup", 0, 30, 800, 900)] },
        Scene(name: "sign-in", tellsAll: false, isListed: false) {
            [part("AXTextField", 20, 100, 200, 24, "Password", [], [kAXSubroleAttribute: "AXSecureTextField"]), part("AXButton", 20, 140, 100, 24, "Sign in")] + text(34, 20, 180, 760)
        },
        Scene(name: "sheet of numbers", tellsAll: false, isListed: false) { [part("AXTable", 0, 80, 800, 800, nil, (0..<400).map { part("AXCell", 40 * ($0 % 20), 80 + 40 * ($0 / 20), 40, 40) })] },
        Scene(name: "app that hangs", tellsAll: false, isListed: false) {
            let hung = part("AXGroup", 0, 80, 800, 850)
            hung.silent = [kAXChildrenAttribute]
            return [bar(["Save"]), hung]
        },
    ]

    /// A part of the window is drawn, and nothing at all says so.
    private static let strips = [
        Scene(name: "drawn side, 200 wide", tellsAll: false, isListed: false) { [part("AXTextArea", 0, 30, 600, 900, "Letter")] },
        Scene(name: "drawn side, 150 wide", tellsAll: false, isListed: false) { [part("AXTextArea", 150, 30, 650, 900, "Letter")] },
        Scene(name: "drawn side, 100 wide", tellsAll: false, isListed: false) { [part("AXTextArea", 100, 30, 700, 900, "Letter")] },
        Scene(name: "drawn side below a bar, 150 wide", tellsAll: false, isListed: false) { [bar(["Back"]), part("AXTextArea", 150, 80, 650, 850, "Letter")] },
        Scene(name: "drawn strip below, 150 high", tellsAll: false, isListed: false) { [part("AXTextArea", 0, 30, 800, 750, "Letter")] },
        Scene(name: "drawn strip below, 100 high", tellsAll: false, isListed: false) { [part("AXTextArea", 0, 30, 800, 800, "Letter")] },
        Scene(name: "drawn bar, 60 high", tellsAll: false, isListed: false) { [part("AXTextArea", 0, 90, 800, 840, "Letter")] },
        Scene(name: "drawn tabs, 40 high", tellsAll: false, isListed: false) { [bar(["Back"]), part("AXTextArea", 0, 120, 800, 810, "Letter")] },
    ]

    private static func screen(_ scene: Scene) -> MadeUpScreen {
        let world = MadeUpScreen()
        world.menuBar(10, ["File", "Edit", "View"])
        world.dock(["Mail", "Notes", "Music"])
        world.window(10, scene.size, scene.parts(), isFull: false)
        world.window(11, CGRect(x: 700, y: 200, width: 300, height: 500), [part("AXButton", 850, 300, 80, 20, "Beside"), part("AXButton", 710, 300, 60, 20, "Behind")])
        world.desktop([])
        return world
    }

    @Test func aListIsWholeOnlyIfTheAppsTellNearlyAll() {
        for scene in Self.honest + Self.gaps {
            let world = Self.screen(scene)
            let labels = world.labels()
            #expect((labels != nil) == scene.isListed, "\(scene.name): \(String(describing: world.gap))")
            #expect(labels?.contains("Beside") ?? true, "\(scene.name)")
            #expect(scene.tellsAll || labels == nil, "\(scene.name)")
            if scene.size == Self.front { #expect(labels?.contains("Behind") != true, "\(scene.name)") }
        }
    }

    @Test func theLargestGapIsFound() {
        func gap(_ told: [CGRect], _ pieces: [CGRect] = [CGRect(x: 100, y: 100, width: 400, height: 400)]) -> CGFloat { Blankness(of: pieces, told: told).gap }
        #expect(gap([]) == 160_000 && gap([CGRect(x: 0, y: 0, width: 900, height: 900)]) == 0)
        // Ten points around a thing belong to it.
        #expect(gap([CGRect(x: 110, y: 110, width: 380, height: 180)]) == 80_000)
        #expect(gap([CGRect(x: 290, y: 110, width: 20, height: 380)]) == 72_000)
        // Two pieces of a window that something else covers in the middle are not one.
        #expect(gap([], [CGRect(x: 0, y: 0, width: 300, height: 200), CGRect(x: 400, y: 0, width: 200, height: 200)]) == 60_000)
        #expect(gap([]) == 160_000 && Blankness(of: [], told: []).gap == 0 && Blankness(of: [.null, .infinite], told: []).gap == 0)
        let none = CGFloat.nan
        #expect(gap([.infinite]) == 0 && gap([.null, CGRect(x: none, y: 100, width: none, height: 50)]) == 160_000)
        #expect(gap([], [CGRect(x: none, y: none, width: none, height: none)]) == 0)
        #expect(!Blankness(of: [CGRect(x: 0, y: 0, width: 190, height: 200)], told: []).isTooLarge(), "a small window")
    }

    /// What a smaller or larger limit would do.
    @Test func theLimitIsWhereItCostsLeast() {
        for limit in [0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.5, 1.0] {
            func count(_ scenes: [Scene]) -> [String] { scenes.filter { (try? Self.screen($0).read(mostBlank: limit, mostBare: 1).get()) != nil }.map(\.name) }
            let (whole, wrong) = (count(Self.honest), count(Self.gaps))
            print("Limit \(limit): \(whole.count) of \(Self.honest.count) honest windows, \(wrong.count) of \(Self.gaps.count) others \(wrong)")
            if limit >= 0.99 { #expect(whole.count == Self.honest.count) }
            if limit <= Blankness.most { #expect(wrong.isEmpty) }
            if limit == Blankness.most { #expect(whole.count == 10 && Self.honest.count == 17, "the README has these numbers") }
        }
    }

    /// What lies in the bare window has a limit of its own, which costs none of the honest windows.
    @Test func drawnStripsAreNoticed() {
        for limit in [0.03, Blankness.mostBare, 0.08, 0.15, 1] {
            func count(_ scenes: [Scene]) -> [String] { scenes.filter { (try? Self.screen($0).read(mostBare: limit).get()) != nil }.map(\.name) }
            let (whole, wrong) = (count(Self.honest), count(Self.strips))
            print("Bare limit \(limit): \(whole.count) of \(Self.honest.count) honest windows, \(wrong.count) of \(Self.strips.count) strips \(wrong)")
            if limit == Blankness.mostBare { #expect(whole.count == 10 && wrong == ["drawn tabs, 40 high"], "the README has these numbers") }
            if limit == 1 { #expect(whole.count == 10 && wrong.count == Self.strips.count) }
        }
    }
}
