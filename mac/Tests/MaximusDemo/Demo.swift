import Foundation
import MaximusKit
import MaximusRustCore

/// A whole computer for the tests: a made-up world, a scripted server and the real safety core.
@MainActor public final class Demo {
    public let world = PracticeWorld()
    public let computer: PracticeComputer
    public let server: ScriptedServer
    public let screen = FakeScreen()
    public let microphone = FakeMicrophone()
    public let session: Session
    private let clock: any SessionClock

    /// Decides with the same Rust core as the real computer, but its input only reaches the made-up world.
    public init(clock: any SessionClock, answersForPerson: Bool = false, settings: AppSettings = AppSettings(), core: (any Core)? = nil) {
        self.clock = clock
        computer = PracticeComputer(world: world, clock: clock)
        server = ScriptedServer(world: world, computer: computer, clock: clock)
        server.answersForPerson = answersForPerson
        session = Session(
            core: core ?? RustCore(settings: settings.core), screen: screen, microphone: microphone, targets: computer,
            input: computer, link: server, clock: clock, destination: "practice", speed: .deliberate)
        server.onPerson = { [weak self] in self?.play($0) }
        server.onSpeak = { [weak self] in self?.microphone.hear() }
        server.isAsking = { [weak self] in self?.session.approval != nil }
        session.connect()
    }

    private func play(_ move: PersonMove) {
        switch move {
        case .talk: session.setMicrophone(on: true)
        case .takeOver: session.personUsed(.mouse)
        case .stop: session.stop()
        case .removeDrawing(let name): server.id(of: name).map(session.remove(drawing:))
        case .clearDrawings: session.submit("Clear that")
        case .sayYes: session.approval.map { session.answer($0, yes: true) }
        }
    }

    /// A press of the person in the made-up window. It is the person's input, so it also takes over.
    public func personPressed(_ id: String) {
        session.personUsed(.mouse)
        world.press(id)
    }
}

extension [Permission: PermissionState] {
    /// What a person has who went through setup.
    public static func all(but refused: [Permission] = []) -> Self {
        .init(uniqueKeysWithValues: Permission.allCases.map { ($0, refused.contains($0) ? .notYet : .allowed) })
    }
}
