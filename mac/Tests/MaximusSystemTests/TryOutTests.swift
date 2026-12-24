import CoreGraphics
import MaximusDemo
import MaximusKit
import MaximusRustCore
import Testing

@testable import MaximusSystem

/// "Try each part", with the practice window as the computer and the Rust core in between.
@MainActor struct TryOutTests {
    let clock = ManualClock()
    let world = PracticeWorld()
    let computer: PracticeComputer
    let screen = FakeScreen()
    let microphone = FakeMicrophone()
    let link: TryOutLink
    let session: Session

    init() {
        computer = PracticeComputer(world: world, clock: clock)
        let bar = PracticeWorld.find("Bar")?.centre
        link = TryOutLink(reader: computer, clock: clock) { bar }
        session = Session(
            core: RustCore(), screen: screen, microphone: microphone, targets: computer, input: computer, link: link,
            clock: clock, destination: "test")
        link.session = session
        session.connect()
    }

    private func press(_ step: TryOutStep) { session.submit(step.words) }

    @Test func lookingCountsPicturesAndThenStops() {
        press(.look)
        #expect(link.isBusy && session.isCapturing)
        screen.give()
        clock.advance(by: 3100)
        #expect(link.outcome.hasPrefix("2 pictures") && link.picture != nil)
        #expect(!link.isBusy && !session.isCapturing && !screen.isOn)
        link.forgetPicture()
        #expect(link.picture == nil, "an app in it was hidden")
        press(.look)
        #expect(link.picture != nil)
        session.passwordField(focused: true)
        #expect(link.picture == nil, "a password is being typed")
        session.passwordField(focused: false)
        #expect(link.picture != nil)
        session.stop()
        #expect(link.picture == nil && link.outcome == "Stopped.")
    }

    @Test func listeningCountsSamplesAndThenMutes() {
        press(.listen)
        #expect(microphone.isOn)
        microphone.onSamples?([0.1, -0.5])
        clock.advance(by: 5100)
        #expect(link.outcome.hasPrefix("2 samples, loudest 50%"))
        #expect(!microphone.isOn && !link.isBusy)
    }

    @Test func namingPressesNothing() {
        press(.read)
        press(.press)
        clock.advance(by: 3100)
        #expect(link.outcome == "“Bar”, button, in Practice window")
        clock.advance(by: 3000)
        #expect(world.chart == .line && computer.performed.isEmpty, "a second press while busy is ignored")
    }

    @Test func readingAWindowSaysHowItWent() {
        let whole = WindowLook(parts: 812, seconds: 0.416, end: .whole)
        let cases: [(WindowCheck, String)] = [
            (.read(app: "Mail", whole), "Mail: 812 parts in 0.42 seconds, read to its end. Nothing"),
            (.read(app: "Mail", WindowLook(parts: 700, seconds: 2, end: .tooLong)),
             "Mail: 700 parts in 2.00 seconds, not read to its end, because it takes too long. Nothing"),
            (.nothing, "No window of another app"), (.hidden, "You hid that app"),
        ]
        for (check, expected) in cases {
            let link = TryOutLink(reader: computer, clock: clock, checkWindow: { $0(check) }) { nil }
            link.send(track: "maximus.typed", payload: ["text": .string(TryOutStep.window.words)])
            #expect(link.isBusy && link.outcome.contains("another app"))
            clock.advance(by: 3100)
            #expect(link.outcome.hasPrefix(expected) && !link.isBusy, "\(link.outcome)")
        }
    }

    @Test func pressingGoesThroughTheCore() {
        press(.press)
        clock.advance(by: 6000)
        #expect(world.chart == .bar && link.outcome == "The core's answer: done.")
        #expect(!session.isCapturing)
    }

    @Test func typingGoesThroughTheCoreIntoWhatHasTheKeyboard() {
        world.press("notes")
        press(.type)
        #expect(link.outcome.contains("empty document"))
        clock.advance(by: 20_000)
        #expect(world.text["notes"]?.hasSuffix(TryOutLink.typed) == true && link.outcome == "The core's answer: done.")
    }

    private final class HiddenOnly: TargetReading {
        func read(_ check: TargetCheck, reply: @escaping @MainActor (ControlReading) -> Void) { reply(.hidden) }
    }

    @Test func aHiddenAppIsNotNamed() {
        let link = TryOutLink(reader: HiddenOnly(), clock: clock) { ScreenPoint(x: 1, y: 1) }
        link.send(track: "maximus.typed", payload: ["text": .string(TryOutStep.read.words)])
        clock.advance(by: 3100)
        #expect(link.outcome == "You hid that app, so Maximus stays out of it.")
    }

    @Test func circlingDrawsAndLeavesTheControlAlone() {
        press(.circle)
        clock.advance(by: 6000)
        #expect(session.drawings.count == 1 && world.chart == .line)
        #expect(link.outcome == "The core's answer: done.")
    }

    @Test func stopEndsATry() {
        press(.press)
        clock.advance(by: 1000)
        session.stop()
        clock.advance(by: 6000)
        #expect(link.outcome == "Stopped." && computer.performed.isEmpty && !link.isBusy)
    }

    @Test func secretsAndEmptyPlacesAreSaid() {
        for (tab, expected) in [("tab-Sign in", "left to you"), ("tab-Draft", "No control could be read")] {
            let world = PracticeWorld()
            world.press(tab)
            let clock = ManualClock()
            let computer = PracticeComputer(world: world, clock: clock)
            let link = TryOutLink(reader: computer, clock: clock) { ScreenPoint(x: 500, y: tab == "tab-Draft" ? 990 : 450) }
            link.send(track: "maximus.typed", payload: ["text": .string(TryOutStep.read.words)])
            clock.advance(by: 3100)
            #expect(link.outcome.contains(expected), "\(link.outcome)")
        }
        let nowhere = TryOutLink(reader: computer, clock: clock) { nil }
        nowhere.send(track: "maximus.typed", payload: ["text": .string(TryOutStep.read.words)])
        clock.advance(by: 3100)
        #expect(nowhere.outcome.contains("not on the main display"))
    }

    @Test func anyOtherRequestGetsAPlainAnswer() {
        session.submit("Book a flight")
        #expect(session.reply.contains("no server yet") && !session.isCapturing)
        press(.read)
        link.disconnect()
        clock.advance(by: 4000)
        #expect(!link.isBusy && link.outcome.hasPrefix("Put the pointer"))
    }
}
