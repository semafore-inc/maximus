import MaximusDemo
import Testing

@testable import MaximusKit

/// The server says in the middle of a connection that it cannot hear any more, or that it can again.
@MainActor struct ServerVoiceTests {
    private final class Link: ServerLink {
        var onEvent: ((ServerEvent) -> Void)?
        var samples = 0, asked: [String] = []
        func connect() {}
        func disconnect() {}
        func send(track: String, payload: JSONValue) { if let text = payload["text"]?.string { asked.append(text) } }
        func send(_ frame: CapturedFrame) {}
        func send(samples: [Float]) { self.samples += samples.count }
        func drop(_ why: Dropping) {}
    }

    private let clock = ManualClock(), core = Recorder(), link = Link(), microphone = FakeMicrophone(), ear = MadeUpEar()

    init() {
        core.answers["connection"] = #"[{"effect":"epoch","epoch":1},{"effect":"bar","state":"idle","text":""}]"#
        clock.advance(by: 5000)
    }

    private func session(hearing: MadeUpEar? = nil) -> Session {
        let computer = PracticeComputer(world: PracticeWorld(), clock: clock)
        return Session(
            core: core, screen: FakeScreen(), microphone: microphone, targets: computer, input: computer, link: link, clock: clock,
            destination: "test", hearing: hearing, heardHere: hearing == nil ? .later : .everything)
    }
    private func connect(_ fields: [String: JSONValue] = ["voice": true]) {
        link.onEvent?(.link(.connected))
        link.onEvent?(.connection(up: true))
        link.onEvent?(.ready(.object(fields.merging(["v": 1, "epoch": 1]) { $1 })))
    }
    private func sound(_ level: Float, ms: Int) {
        for _ in 0..<(ms / 20) {
            clock.advance(by: 20)
            microphone.hear((0..<320).map { $0.isMultiple(of: 2) ? level : -level })
        }
    }
    private var speech: [String] {
        core.events.filter { $0["event"]?.string == "speech" }.map { ($0["state"]?.string ?? "") + ($0["cut"]?.bool == true ? " cut" : "") }
    }

    @Test func whoWasSpeakingIsToldAndTheSentenceIsCut() {
        let session = session()
        connect()
        session.listen()
        sound(0.001, ms: 1500)
        sound(0.2, ms: 400)
        link.onEvent?(.speech(.started, text: ""))
        link.onEvent?(.speech(.partial, text: "do not", sentence: 1))
        let before = link.samples
        link.onEvent?(.voice(false))
        #expect(speech.last == "ended cut" && session.transcript.isEmpty)
        #expect(session.microphone == .off && !microphone.isOn && session.voiceWords == "No voice")
        #expect(session.problem == HeardHere.stoppedHearing && session.cannotHear == HeardHere.stoppedHearing)
        let count = speech.count
        sound(0.2, ms: 1000)
        link.onEvent?(.speech(.started, text: "delete it"))
        session.setMicrophone(on: true)
        #expect(link.samples == before && speech.count == count && session.microphone == .off)
    }

    /// The rest of what was being said could mean the opposite of the whole sentence.
    @Test func itComesBackByItselfButNotForTheRestOfASentence() {
        let session = session()
        connect()
        session.listen()
        sound(0.001, ms: 1500)
        sound(0.2, ms: 400)
        link.onEvent?(.speech(.started, text: ""))
        link.onEvent?(.voice(false))
        let before = link.samples
        link.onEvent?(.voice(true))
        #expect(session.microphone == .on && microphone.isOn && session.voiceWords == "Mic on" && session.problem == nil)
        sound(0.2, ms: 600)
        #expect(link.samples == before)
        sound(0.001, ms: 1200)
        sound(0.2, ms: 400)
        #expect(link.samples > before)
        #expect(session.cannotHear == HeardHere.later.cannotHear, "what helps with another server is something else")
    }

    /// The microphone is on by itself, so it says nothing about what they want.
    @Test func whoOnlyTypesSeesNoError() {
        let session = session()
        connect()
        session.listen()
        sound(0.001, ms: 1500)
        session.submit("open the budget")
        link.onEvent?(.voice(false))
        #expect(session.problem == nil && session.voiceWords == "No voice")
        session.submit("and then the calendar")
        #expect(session.problem == nil)
        // Now they want to speak.
        session.setMicrophone(on: true)
        #expect(session.problem == HeardHere.stoppedHearing)
    }

    @Test func whoPressedTalkIsTold() {
        let session = session()
        connect()
        session.setMicrophone(on: true)
        link.onEvent?(.voice(false))
        #expect(session.problem == HeardHere.stoppedHearing)
    }

    @Test func whoeverIsMutedStaysMuted() {
        let session = session()
        connect()
        session.setMicrophone(on: true)
        session.setMicrophone(on: false)
        link.onEvent?(.voice(false))
        #expect(session.problem == nil)
        link.onEvent?(.voice(true))
        #expect(session.microphone == .off && session.canHear && session.problem == nil)
    }

    @Test func atAPasswordFieldItWaitsForTheEndOfIt() {
        let session = session()
        connect()
        session.listen()
        session.passwordField(focused: true)
        link.onEvent?(.voice(false))
        link.onEvent?(.voice(true))
        #expect(!microphone.isOn)
        session.passwordField(focused: false)
        #expect(session.microphone == .on && microphone.isOn)
        session.passwordField(focused: true)
        link.onEvent?(.voice(false))
        session.passwordField(focused: false)
        #expect(session.microphone == .off && !microphone.isOn)
    }

    /// What `ready` says replaces it.
    @Test func itHoldsForOneConnection() {
        let session = session()
        connect()
        session.setMicrophone(on: true)
        link.onEvent?(.voice(false))
        link.onEvent?(.connection(up: false))
        link.onEvent?(.voice(false))
        connect()
        #expect(session.microphone == .on && session.canHear && session.problem == nil)
        #expect(session.cannotHear == HeardHere.later.cannotHear)
    }

    /// An unused connection ends. The next word makes a new one, and that server may hear.
    @Test func afterARestTheMicrophoneIsBack() {
        let session = session()
        connect()
        session.setMicrophone(on: true)
        link.onEvent?(.voice(false))
        link.onEvent?(.link(.resting))
        #expect(session.microphone == .on && session.canHear && session.problem == nil)
    }

    /// VoiceOver says it, and only the server knows. After a rest the microphone is on without one.
    @Test func onlyTheServerCanSayThatItHearsAgain() {
        let session = session()
        connect()
        session.setMicrophone(on: true)
        link.onEvent?(.voice(false))
        let old = session.problem
        #expect(old == HeardHere.stoppedHearing && !session.isHeardAgain(after: old))
        link.onEvent?(.voice(true))
        #expect(session.isHeardAgain(after: old) && !session.isHeardAgain(after: nil))
        link.onEvent?(.voice(false))
        link.onEvent?(.link(.resting))
        #expect(session.microphone == .on && session.problem == nil)
        #expect(!session.isHeardAgain(after: old))
    }

    @Test func whoeverTurnedItOffIsNotToldThatTheyAreHeard() {
        let session = session()
        connect()
        session.setMicrophone(on: true)
        link.onEvent?(.voice(false))
        let old = session.problem
        session.toggleMicrophone()
        #expect(session.problem == nil && !session.isHeardAgain(after: old))
        link.onEvent?(.voice(true))
        #expect(session.microphone == .off && !session.isHeardAgain(after: old))
    }

    /// The new server never hears. That is another matter, and has other words.
    @Test func aNextServerThatHearsNobodySaysItsOwnWords() {
        let session = session()
        connect()
        session.setMicrophone(on: true)
        link.onEvent?(.voice(false))
        link.onEvent?(.ready(["v": 1, "epoch": 1, "voice": false]))
        #expect(session.cannotHear == HeardHere.later.cannotHear && session.problem == HeardHere.later.cannotHear)
        #expect(session.microphone == .off)
    }

    /// It is about the sound only, and there is none.
    @Test func whoeverSendsWordsIgnoresIt() {
        let session = session(hearing: ear)
        connect(["words": true, "voice": false])
        session.listen()
        for works in [true, false] {
            link.onEvent?(.voice(works))
            #expect(session.microphone == .on && session.canHear && session.problem == nil)
        }
    }

    /// Without the files for it, no sound may leave, whatever the server says.
    @Test func itOpensNoMicrophoneWhoseSoundHasToStay() {
        let session = session()
        connect()
        session.listen()
        session.hearNobody()
        link.onEvent?(.voice(true))
        #expect(session.microphone == .off && !session.canHear)
    }
}
