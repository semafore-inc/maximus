import ApplicationServices
import MaximusDemo
import MaximusKit
import Testing

@testable import MaximusSystem

/// A made-up screen with a bank that the person hid, and a mail app. No other app is asked anything.
private final class FakeDesk: @unchecked Sendable {
    static let bank = Owner(name: "Bank", bundle: "com.example.bank", isMaximus: false, process: 20)
    static let mail = Owner(name: "Mail", bundle: "com.example.mail", isMaximus: false, process: 30)
    // Tests change these between calls, never during one.
    private var controls: [(CGPoint, FakeNode)] = []
    func put(_ node: FakeNode, at point: CGPoint) { controls = controls.filter { $0.0 != point } + [(point, node)] }
    var focused: FakeNode?
    var focusIsUnknown = false
    var frontWindow: FakeNode?
    var windowIsUnknown = false
    var front: Owner? = mail
    /// Front to back.
    var windows: [HiddenApps.Window]? = []
    /// Runs while the reader waits for the other app.
    var whileReading: () -> Void = {}

    lazy var hidden = HiddenApps(["com.example.bank"], windows: { self.windows }) { [20: "com.example.bank", 30: "com.example.mail"][$0] }
    var finder: ControlFinder {
        ControlFinder(
            isAllowed: { true },
            at: { point in
                self.whileReading()
                return self.controls.first { $0.0 == point }.map { Element($0.1) }
            },
            focused: {
                if self.focusIsUnknown { throw NoAnswer() }
                return self.focused.map(Element.init)
            }, focusedApp: { self.front },
            frontWindow: { _ in
                if self.windowIsUnknown { throw NoAnswer() }
                return self.frontWindow.map(Element.init)
            })
    }
    static func button(_ label: String, _ owner: Owner) -> FakeNode { FakeNode("AXButton", [kAXTitleAttribute: label], app: owner) }
}

@MainActor struct HiddenAppsTests {
    private let desk = FakeDesk()
    private let here = CGPoint(x: 100, y: 100)
    private let there = CGPoint(x: 500, y: 500)
    private let whole = CGRect(x: 0, y: 0, width: 1000, height: 1000)
    private var reader: AccessibilityReader {
        AccessibilityReader(hidden: desk.hidden, finder: desk.finder) { _ in CGRect(x: 0, y: 0, width: 1000, height: 1000) }
    }

    /// The server clicked near the edge of a control. It learns where the middle is, but only if a click there would reach it.
    @Test func theMiddleOfAControlIsToldIfItShowsThere() {
        let button = MadeUpScreen.part("AXButton", CGRect(x: 90, y: 80, width: 200, height: 40), name: "Send")
        let (middle, screen) = (CGPoint(x: 190, y: 100), CGRect(x: 0, y: 0, width: 1000, height: 500))
        desk.put(button, at: here)
        #expect(reader.readNow(here, end: nil, on: screen).middle == nil, "nothing is known about that point")
        desk.put(button, at: middle)
        #expect(reader.readNow(here, end: nil, on: screen).middle == ScreenPoint(x: 190, y: 200))
        desk.put(FakeDesk.button("Close", FakeDesk.mail), at: middle)
        let covered = reader.readNow(here, end: nil, on: screen)
        #expect(covered.middle == nil && covered.at.label == "Send")
        let half = CGRect(x: 0, y: 0, width: 150, height: 500)
        desk.put(button, at: CGPoint(x: 120, y: 100))
        #expect(reader.readNow(here, end: nil, on: half).middle == ScreenPoint(x: 800, y: 200), "only a part is on this display")
        desk.put(FakeDesk.button("No place", FakeDesk.mail), at: here)
        #expect(reader.readNow(here, end: nil, on: screen).middle == nil)
    }

    /// For text and keys, it is the control that has the keyboard.
    @Test func theFieldWithTheKeyboardSaysWhereItIs() {
        let field = MadeUpScreen.part("AXTextField", CGRect(x: 90, y: 80, width: 200, height: 40), name: "To")
        let (middle, screen) = (CGPoint(x: 190, y: 100), CGRect(x: 0, y: 0, width: 1000, height: 500))
        desk.focused = field
        #expect(reader.readNow(nil, end: nil, on: screen).middle == nil, "nothing is known about that point")
        desk.put(field, at: middle)
        #expect(reader.readNow(nil, end: nil, on: screen).middle == ScreenPoint(x: 190, y: 200))
        #expect(reader.readNow(nil, end: nil, on: screen.offsetBy(dx: 1000, dy: 0)).middle == nil, "it is on another display")
        desk.put(FakeDesk.button("Close", FakeDesk.mail), at: middle)
        #expect(reader.readNow(nil, end: nil, on: screen).middle == nil)
    }

    /// The core is told that nothing may be touched there, and not one word about why.
    @Test func nothingReadFromAHiddenAppLeavesTheReader() throws {
        desk.put(FakeDesk.button("Balance: 12,345", FakeDesk.bank), at: here)
        desk.put(FakeDesk.button("Send", FakeDesk.mail), at: there)
        #expect(reader.readNow(here, end: nil) == .hidden)
        #expect(reader.readNow(there, end: nil).at.label == "Send")
        let drag = reader.readNow(there, end: here)
        #expect(drag.at.label == "Send" && drag.to == .hidden && drag.at != .hidden)
        #expect(ControlReading.hidden.at.app.isEmpty && ControlReading.hidden.at.bundle == nil && ControlReading.hidden.context.isEmpty)
    }

    @Test func aHiddenWindowInFrontCountsEvenIfAnotherAppAnswers() {
        desk.put(FakeDesk.button("Send", FakeDesk.mail), at: here)
        let (bank, mail) = (HiddenApps.Window(process: 20, frame: whole), HiddenApps.Window(process: 30, frame: whole))
        let dock = HiddenApps.Window(process: 1, frame: whole)
        desk.windows = [dock, bank, mail]
        #expect(reader.readNow(here, end: nil) == .hidden, "the picture shows the mail, but the click would land on the bank")
        #expect(desk.hidden.areInTheWay(at: here))
        desk.windows = [dock, mail, bank]
        #expect(reader.readNow(here, end: nil).at.label == "Send", "behind it does no harm")
        #expect(desk.hidden.areInTheWay(at: here), "without knowing whose control it is, any hidden window counts")
        desk.windows = [HiddenApps.Window(process: 20, frame: CGRect(x: 400, y: 400, width: 200, height: 200)), mail]
        #expect(reader.readNow(here, end: nil).at.label == "Send" && reader.readNow(here, end: there).to == .hidden)
        desk.windows = nil
        #expect(reader.readNow(here, end: nil) == .hidden, "macOS did not say")
        desk.hidden.replace([])
        #expect(!desk.hidden.areInTheWay(at: here))
    }

    @Test func aPageInAnotherProcessBelongsToItsWindow() {
        let page = FakeDesk.button("Pay", Owner(name: "Web Content", bundle: "com.example.webcontent", isMaximus: false, process: 40))
        page.values[kAXWindowAttribute] = Element(FakeNode("AXWindow", app: FakeDesk.bank))
        desk.put(page, at: here)
        #expect(reader.readNow(here, end: nil) == .hidden)
    }

    @Test func aHiddenAppWithTheKeyboardIsLeftAlone() throws {
        desk.focused = FakeNode("AXTextField", [kAXValueAttribute: "12,345"], app: FakeDesk.bank)
        #expect(reader.readNow(nil, end: nil) == .hidden)
        #expect(throws: NoAnswer.self) { try reader.focusIdentity() }
        desk.focused = nil
        desk.front = FakeDesk.bank
        #expect(reader.readNow(nil, end: nil) == .hidden)
        #expect(throws: NoAnswer.self) { try reader.focusIdentity() }
    }

    @Test func withNothingFocusedTheAppInFrontIsStillNamed() throws {
        let reading = reader.readNow(nil, end: nil)
        #expect(reading.at == Place(found: false, app: "Mail", bundle: "com.example.mail"))
        #expect(try reading.identity == reader.focusIdentity() && reading.identity?.process == 30)
        desk.front = Owner(name: "Maximus", bundle: "own", isMaximus: true)
        #expect(reader.readNow(nil, end: nil).at.own)
        desk.focusIsUnknown = true
        #expect(reader.readNow(nil, end: nil) == .nothing, "not knowing is not the same as nothing")
        desk.focusIsUnknown = false
        desk.front = nil
        #expect(reader.readNow(nil, end: nil) == .nothing)
    }

    /// Delete can remove whatever is selected there, so the window is what a yes is about.
    @Test func withNothingFocusedTheWindowInFrontIsRead() {
        let window = FakeNode("AXWindow", [kAXTitleAttribute: "Taxes"], app: FakeDesk.mail)
        window.values[kAXChildrenAttribute] = [Element(FakeNode("AXTextField", [kAXTitleAttribute: "Name", kAXValueAttribute: "2026"]))]
        desk.frontWindow = window
        let reading = reader.readNow(nil, end: nil)
        #expect(reading.window == "Taxes" && reading.context == [Detail("Name", "2026"), WindowReader.reminder])
        #expect(reader.readNow(nil, end: nil, window: .never).isSameControl(as: reading))
        desk.windowIsUnknown = true
        #expect(reader.readNow(nil, end: nil).isIncomplete)
        desk.windowIsUnknown = false
        desk.frontWindow = FakeNode("AXWindow", [kAXTitleAttribute: "Balance"], app: FakeDesk.bank)
        #expect(reader.readNow(nil, end: nil) == .hidden)
    }

    @Test func aMenuBelongsToTheWindowInFront() {
        let window = FakeNode("AXWindow", [kAXTitleAttribute: "New message"], app: FakeDesk.mail)
        window.values[kAXChildrenAttribute] = [Element(FakeNode("AXTextField", [kAXTitleAttribute: "To", kAXValueAttribute: "priya@example.com"]))]
        desk.frontWindow = window
        desk.put(FakeNode("AXMenuItem", [kAXTitleAttribute: "Send"], app: FakeDesk.mail), at: here)
        let menu = reader.readNow(here, end: nil)
        #expect(menu.context == [WindowReader.menuNote, Detail("To", "priya@example.com"), WindowReader.reminder])
        desk.windowIsUnknown = true
        #expect(reader.readNow(here, end: nil).isIncomplete)
        // An icon on the desktop has nothing to do with the window that Finder has in front.
        desk.windowIsUnknown = false
        desk.put(FakeNode("AXImage", [kAXTitleAttribute: "Taxes"], app: FakeDesk.mail), at: here)
        let icon = reader.readNow(here, end: nil, window: .always)
        #expect(icon.window == nil && icon.context.isEmpty && !icon.isIncomplete, "the card says that it was not read")
        let other = FakeNode("AXWindow", [kAXTitleAttribute: "Other"], app: FakeDesk.mail)
        other.values[kAXChildrenAttribute] = [Element(FakeNode("AXTextField", [kAXTitleAttribute: "Name", kAXValueAttribute: "2026"]))]
        desk.put(other, at: here)
        let itself = reader.readNow(here, end: nil, window: .always)
        #expect(itself.window == "Other" && itself.context.first == Detail("Name", "2026"))
    }

    @Test func partsOfAHiddenAppInsideAWindowAreLeftOutAndSaid() {
        let window = FakeNode("AXWindow", app: FakeDesk.mail)
        let field = FakeNode("AXTextField", [kAXTitleAttribute: "Balance", kAXValueAttribute: "12,345"], app: FakeDesk.bank)
        window.values[kAXChildrenAttribute] = [Element(field)]
        #expect(WindowReader.context(Element(window), isHidden: desk.hidden.contains) == nil)
    }

    @Test func anAppHiddenDuringTheLookIsNotReported() async {
        desk.hidden.replace([])
        desk.put(FakeDesk.button("Balance: 12,345", FakeDesk.bank), at: here)
        let hidden = desk.hidden
        desk.whileReading = { if hidden.now.isEmpty { hidden.replace(["com.example.bank"]) } }
        // Kept until the answer is there.
        let reader = reader
        let check = TargetCheck(id: "a", display: 1, point: ScreenPoint(x: 100, y: 100), target: nil)
        let reading = await withCheckedContinuation { done in reader.read(check) { done.resume(returning: $0) } }
        #expect(reading == .hidden)
    }

    @Test func theSameWordsOnAnotherButtonGiveAnotherIdentity() {
        desk.put(FakeDesk.button("Send", FakeDesk.mail), at: here)
        let first = reader.readNow(here, end: nil)
        #expect(reader.readNow(here, end: nil).isSameControl(as: first))
        desk.put(FakeDesk.button("Send", FakeDesk.mail), at: here)
        #expect(!reader.readNow(here, end: nil).isSameControl(as: first))
    }

    // MARK: Passwords and the pointer

    @Test func aPasswordIsNoticedAtOnce() {
        var told: [Bool] = []
        // Any flag that can be shared will do.
        let secure = OwnKeyboard()
        var answers: [@MainActor (Bool?) -> Void] = []
        let watch = PasswordWatch(isSecureInputOn: { secure.isHeld }, isPasswordFocused: { answers.append($0) }, onPassword: { told.append($0) })
        secure.isHeld = true
        watch.look()
        #expect(told == [true], "without waiting for the other app")
        secure.isHeld = false
        watch.look()
        #expect(answers.count == 1, "one question at a time")
        answers[0](false)
        #expect(told == [true] && answers.count == 2, "that answer may be about the field before")
        answers[1](true)
        #expect(told == [true, true], "a password field, even if macOS does not hide the keys")
        watch.look()
        answers[2](false)
        #expect(told.last == false)
        watch.look()
        answers[3](nil)
        #expect(told.count == 3, "an app that does not answer changes nothing")
        watch.look()
        watch.look(isPoll: true)
        answers[4](false)
        #expect(told.count == 4 && answers.count == 5, "the poll does not keep a slow app from answering")
        watch.look()
        watch.stop()
        answers[5](true)
        #expect(told.count == 4, "nothing after the end")
        #expect(PasswordWatch.isPassword(desk.finder) == false)
        desk.focused = FakeNode("AXTextField", [kAXSubroleAttribute: "AXSecureTextField"])
        #expect(PasswordWatch.isPassword(desk.finder) == true)
        desk.focused?.silent = [kAXSubroleAttribute]
        #expect(PasswordWatch.isPassword(desk.finder) == nil)
        desk.focused = FakeNode("AXTextField")
        #expect(PasswordWatch.isPassword(desk.finder) == false)
        desk.focusIsUnknown = true
        #expect(PasswordWatch.isPassword(desk.finder) == nil)
    }

    /// Stop needs the main thread, so it must never wait for another app.
    @Test func anAppThatHangsDoesNotHoldUpTheMainThread() async {
        final class Seen: @unchecked Sendable {
            let lock = NSLock()
            var onMain: [Bool] = []
            var changed: [@MainActor @Sendable () -> Void] = []
        }
        @MainActor final class Desk {
            var app: pid_t = 30
            var changes = 0
            var attached: [pid_t] = []
        }
        let (seen, hung) = (Seen(), DispatchSemaphore(value: 0))
        let desk = Desk()
        let done = OwnKeyboard()
        let notices = FocusNotices(
            front: { desk.app },
            register: { process, changed in
                seen.lock.withLock {
                    seen.onMain.append(Thread.isMainThread)
                    seen.changed.append(changed)
                }
                // App 30 hangs until the test lets it answer.
                if process == 30 { _ = hung.wait(timeout: .now() + 5) }
                if process == 30 { done.isHeld = true }
                return FocusRegistration(attach: { desk.attached.append(process) }, detach: { desk.attached.removeAll { $0 == process } })
            }, onChange: { desk.changes += 1 })
        let start = ContinuousClock.now
        notices.follow()
        #expect(ContinuousClock.now - start < .milliseconds(50) && desk.changes == 1, "it looks at once, without waiting")
        desk.app = 40
        notices.follow()
        for _ in 0..<200 where desk.attached.isEmpty { try? await Task.sleep(for: .milliseconds(10)) }
        #expect(desk.attached == [40] && desk.changes == 3, "the next app does not wait for the one that hangs")
        hung.signal()
        for _ in 0..<200 where !done.isHeld { try? await Task.sleep(for: .milliseconds(10)) }
        try? await Task.sleep(for: .milliseconds(50))
        #expect(desk.attached == [40] && desk.changes == 3, "an answer that comes too late counts for nothing")
        seen.lock.withLock { seen.changed }.forEach { $0() }
        #expect(desk.changes == 4, "only the app in front")
        notices.stop()
        #expect(desk.attached.isEmpty && seen.lock.withLock { seen.onMain == [false, false] })
    }

    /// "Try each part" tells how long a window takes and whether it was read to its end, and nothing that is in it.
    @Test func aWindowCanBeTriedOut() {
        let reader = AccessibilityReader(hidden: desk.hidden, finder: desk.finder) { _ in self.whole }
        let (window, box) = (FakeNode("AXWindow", app: FakeDesk.mail), FakeNode("AXTextField", [kAXValueAttribute: "secret plan"], app: FakeDesk.mail))
        window.values[kAXChildrenAttribute] = [Element(box), Element(FakeNode("AXStaticText", [kAXValueAttribute: "Hi"], app: FakeDesk.mail))]
        #expect(reader.checkWindowNow() == .nothing)
        desk.frontWindow = window
        func ends() -> [WindowLook.End] {
            guard case .read("Mail", let look) = reader.checkWindowNow() else { return [] }
            #expect(!look.words.contains("secret"))
            if look.end == .whole { #expect(look.parts == 3) }
            return [look.end]
        }
        #expect(ends() == [.whole])
        box.silent = [kAXValueAttribute]
        #expect(ends() == [.noAnswer])
        window.isSecureInputOn = true
        #expect(ends() == [.password])
        window.isSecureInputOn = false
        window.values[kAXChildrenAttribute] = (0...WindowReader.mostParts).map { _ in Element(FakeNode("AXGroup", app: FakeDesk.mail)) }
        #expect(ends().allSatisfy { $0 == .tooMuch || $0 == .tooLong })
        desk.windowIsUnknown = true
        #expect(reader.checkWindowNow() == .nothing)
        desk.windowIsUnknown = false
        window.owner = FakeDesk.bank
        #expect(reader.checkWindowNow() == .hidden)
        desk.front = FakeDesk.bank
        #expect(reader.checkWindowNow() == .hidden)
        desk.front = Owner(name: "Maximus", bundle: "own", isMaximus: true)
        #expect(reader.checkWindowNow() == .nothing)
    }

    @Test func thePointerIsLookedUpAtMostTwentyTimesASecond() {
        let clock = ManualClock()
        var (looked, passed): (Int, [CGPoint?]) = (0, [])
        var isBehind = false
        let gate = PointerGate(
            clock: clock,
            isCovered: { point, answer in
                looked += 1
                answer(point.x == 999 || isBehind)
            }, pass: { passed.append($0) })
        for step in 0..<1000 {
            gate.moved(to: CGPoint(x: step, y: 0))
            clock.advance(by: 1)
        }
        #expect(looked <= 21)
        gate.moved(to: CGPoint(x: 1000, y: 0))
        clock.advance(by: 100)
        #expect(passed.last??.x == 1000 && looked <= 22, "the place where it came to rest")
        gate.moved(to: CGPoint(x: 999, y: 0))
        clock.advance(by: 100)
        #expect(passed.last == .some(nil), "over a hidden app")
        gate.moved(to: CGPoint(x: 5, y: 0))
        clock.advance(by: 100)
        let count = passed.count
        gate.lookAgain()
        #expect(passed.count == count, "nothing changed, so nothing is said")
        isBehind = true
        gate.lookAgain()
        gate.lookAgain()
        #expect(passed.count == count + 1 && passed.last == .some(nil), "a hidden app came to be under a pointer that rests")
    }
}
