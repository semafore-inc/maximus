import CoreGraphics
import Foundation
import Observation
import os

private let logger = Logger(subsystem: "inc.semafore.maximus", category: "asking")

/// Maximus's own cursor. It is a drawing, not the person's pointer.
public struct OwnCursor: Sendable, Equatable {
    public var point: ScreenPoint
    public var display: Int
    public var travelMs: UInt64
    public var clicks = 0
}

public struct Drawing: Sendable, Equatable, Identifiable {
    public let action: Action
    public var id: String { action.id }
    static let mostWords = 200
    public init(action: Action) { self.action = action }
    /// Its text, up to what one line can show. A server may send 20,000 characters, which take long to lay out.
    public var words: String { String(String.UnicodeScalarView((action.text ?? "").unicodeScalars.prefix(Self.mostWords))) }
}

/// Joins the core to the screen, the microphone, the input and the server. It decides nothing about safety: it gives
/// the core events and carries out the effects in order.
@MainActor @Observable public final class Session {
    // What the windows show.
    public private(set) var bar = BarState.offline
    public private(set) var barText = "Not connected. Nothing is running"
    public private(set) var transcript = ""
    public private(set) var reply = ""
    public private(set) var approval: Approval?
    /// The card replaced one for the same step, because what it describes changed.
    public private(set) var approvalChanged = false
    /// False for a moment after a card appears, so a press meant for what was there before is not taken as a yes to it.
    public private(set) var canSayYes = false
    /// The question that was there long enough to be read. That stays so while the person writes.
    @ObservationIgnored private var read: Approval?
    public var isRead: Bool { approval != nil && approval == read }
    /// The question can be answered aloud.
    public var hearsYes: Bool { approval != nil && microphone == .on && canHearYes }
    /// The recogniser works, the microphone hears nothing that this Mac plays, and the card can be seen.
    private var canHearYes = false
    public private(set) var drawings: [Drawing] = []
    public private(set) var cursor: OwnCursor?
    public private(set) var microphone = MicrophoneState.off { didSet { followEar() } }
    /// The core allows pictures. The app may still hold them back.
    public private(set) var isCapturing = false
    private var sending = Sending()
    /// What the person typed was not answered yet. During the live view, nothing else shows this.
    private var isWaiting = false
    /// The person paused every picture, also those for a request.
    public private(set) var isPaused = false
    public private(set) var atPassword = false
    public private(set) var problem: String?
    /// How many pictures leave, and how old the one of the last question was. Only for the person to look at.
    public private(set) var pictureNumbers = PictureNumbers()
    /// What the person asked for, if the server gave it up. Stays until they ask for something else or put it away.
    public private(set) var unfinished: String?
    /// The steps of the last request and how they ended, for a request that was not finished.
    public var trail: Trail { request.trail }
    /// Whether the server carries the request out, or only shows, helps or watches.
    private var guiding = Guiding()
    /// The core took the last simple request as a step of its own.
    @ObservationIgnored private var beganHere = false
    /// Whether the last server that answered can turn sound into words. If not, the bar offers no microphone.
    public private(set) var canHear = true
    /// How it stands with the server, if there is one.
    public private(set) var linkState = LinkState.none
    public private(set) var log: [String] = []
    /// The core gave an answer that could not be read. Only a new session with a new core can go on.
    public private(set) var hasFailed = false
    public var destination: String
    public var speed: ActionSpeed

    @ObservationIgnored private let core: any Core
    @ObservationIgnored private let screen: any ScreenCapturing
    @ObservationIgnored private let mic: any MicrophoneCapturing
    @ObservationIgnored private let targets: any TargetReading
    @ObservationIgnored private let input: any InputPerforming
    @ObservationIgnored private let link: any ServerLink
    @ObservationIgnored private let clock: any SessionClock
    @ObservationIgnored private let keyboard: OwnKeyboard
    /// How many requests were typed, so that only the last one gives the keyboard back.
    @ObservationIgnored private var sentWords = 0
    /// How long work waits for the person, and what waits while they write in the bar.
    @ObservationIgnored private lazy var pause = PersonPause(clock: clock) { [weak self] in self?.tell(.userInput($0)) }
    /// Asked again before every picture and every bit of sound, because a notice may come too late.
    @ObservationIgnored private let isTypingPassword: @MainActor () -> Bool
    /// Shut from a stop, or whatever else pauses the sound, until the person speaks again.
    @ObservationIgnored private var voice = VoiceGate()
    /// Turns speech into words on this Mac. Nothing if the server gets the sound.
    @ObservationIgnored private var ear: Listener?
    /// The sentence whose words leave, with the `epoch` of its beginning and the last of its words.
    @ObservationIgnored private var spoken: (name: String, epoch: Int, last: Listener.Words?)?
    /// Nobody can see the screen, because it is locked or asleep.
    @ObservationIgnored private var isAway = false
    /// Why it counts as locked, if that is not plain to see.
    private var awayWhy: String?
    /// The pictures ended by themselves, and begin again in a moment.
    private var isTryingAgain = false
    @ObservationIgnored private var tries = 0
    @ObservationIgnored private var failures = 0
    @ObservationIgnored private var failedAt: UInt64 = 0
    /// How long to wait before each try. Together less than the core waits for a server that confirms no picture.
    static let tryAfterMs: [UInt64] = [1000, 2000, 4000]
    /// Failures that far apart have nothing to do with each other.
    static let calmMs: UInt64 = 60_000
    @ObservationIgnored private var knowsScreen = false
    @ObservationIgnored private var waits = 0
    /// The server was starting or full when it was asked last.
    @ObservationIgnored private var hadToWait = false
    /// When the person last asked for something, if it waits for the server. The bar offers Stop then.
    private var askedAt: UInt64?
    /// Their words. If it gets too late for them, they go back to the person.
    @ObservationIgnored private var askedWords = ""
    /// What they said is not kept, because nobody can tell how long it takes.
    @ObservationIgnored private var hasTalked = false
    /// Somebody who asked longer ago may be doing something else by now. A hosted model takes up to 90 seconds to start.
    static let freshMs: UInt64 = 180_000
    /// The core gives up a request that waited longer than this for a connection. It does not know that a server can take
    /// longer to start, so it is given more time for that one moment.
    @ObservationIgnored private var idleMs = AppSettings().requestIdleMs
    @ObservationIgnored private var hasMoreTime = false
    static let longestWaitMs: UInt64 = 70_000
    /// Whether the words about the pictures can be seen. Without them there are no pictures.
    @ObservationIgnored private var isShown = true
    @ObservationIgnored private var isCardSeen = true
    @ObservationIgnored private var isScreenOn = false
    @ObservationIgnored private var looksAfresh = false
    /// When the microphone went off in the middle of a sentence.
    @ObservationIgnored private var sentenceCutAt: UInt64?
    /// Whether any sound came since the microphone went on. Without it, nothing is known that was not known before.
    @ObservationIgnored private var hasHeard = false
    /// The person pressed Talk to begin something new, and none of it was sent yet.
    @ObservationIgnored private var early: EarlyWords?
    /// What the bar says if nobody turns speech into words.
    public var cannotHear: String { hasStoppedHearing ? HeardHere.stoppedHearing : heardHere.cannotHear }
    @ObservationIgnored private var heardHere: HeardHere
    /// The server could hear on this connection, and cannot now.
    private var hasStoppedHearing = false
    /// They have spoken or pressed Talk since the last time that they turned the microphone off. It is on by itself, so without this nobody
    /// knows whether they only type.
    @ObservationIgnored private var hasSpoken = false
    /// False where the sound has to stay on this Mac and nothing here turns it into words. Then the microphone never opens.
    @ObservationIgnored private var mayBeHeard: Bool
    /// The same for this connection only. The next one may lead to another server.
    @ObservationIgnored private var isHeard = true
    /// The server has said on this connection what it can do.
    @ObservationIgnored private var isReady = false
    /// The person wants to be heard. This holds while something else keeps the microphone off, so that it comes back by itself.
    private var wantsVoice = false
    /// They stopped a start. Until they use Maximus again the microphone stays off, or any noise would begin the next one.
    @ObservationIgnored private var hasStoppedStart = false
    /// They were told once that the server cannot hear them. Not again before one could.
    @ObservationIgnored private var saidCannotHear = false
    /// The microphone came on without a press, and nothing was said yet.
    @ObservationIgnored private var cameByItself = false
    /// The person began to speak while there was no connection, and it took too long to make one.
    @ObservationIgnored private var hasMissedWords = false
    /// Where pictures go from the server. It says so when a connection comes up.
    /// What the server said in `maximus.ready` about who else gets the pictures. It counts for this connection.
    public private(set) var onward = Onward.notSaid
    /// What the server said about itself on this connection, for the About section of the settings. See `Revisions.swift`.
    public private(set) var serverRevisions: ServerRevisions?
    @ObservationIgnored private var request = RequestWords()
    /// Maximus was still at work when the person began to speak.
    @ObservationIgnored private var speechGoesOn = false
    @ObservationIgnored private lazy var stopWord = StopWord(clock: clock, quiet: { [weak self] in self?.voice.quietMs ?? 0 }) { [weak self] in self?.stop() }
    /// After that time, whoever presses Talk begins something new.
    static let sentenceMs: UInt64 = 10_000
    @ObservationIgnored private var waiting: [CoreEvent] = []
    @ObservationIgnored private var isHandling = false
    @ObservationIgnored private var isSpeaking = false
    @ObservationIgnored private var ends = SentenceEnds()
    /// An answer that the person had and has moved on from. The core keeps it for a while after the next request, but it
    /// is not shown again unless the server says it again.
    @ObservationIgnored private var oldAnswer = ""
    @ObservationIgnored private var epoch = 0
    @ObservationIgnored private var pictures = SeenPictures()
    /// From when a picture can show what the last step did.
    @ObservationIgnored private var stepEndedAt: UInt64?
    /// Where the last step with a place was aimed, and until when that matters most in a picture.
    @ObservationIgnored private var aim: (display: Int, point: ScreenPoint, parts: [ScreenPart], until: UInt64)?
    /// The server takes sharp views of a part of the screen, on this connection.
    @ObservationIgnored private var takesDetail = false
    @ObservationIgnored private var lastDetail: UInt64?
    /// Goes up whenever a sharp view that is being taken must not leave any more.
    @ObservationIgnored private var detailRound = 0
    /// How far around the place of a step the sharp view reaches, in thousandths of the display.
    static let detailReach: Double = 100
    /// The largest part that a server may ask for, each way. More than that is what the pictures are for.
    static let mostDetail: Double = 500
    /// What a step did takes a moment to show.
    static let detailSettleMs: UInt64 = 200
    /// No more than one in this time, whoever asks.
    static let detailGapMs: UInt64 = 300
    /// How far around the place of a step its effect is looked for first, in thousandths of the display.
    static let aimReach: Double = 150
    /// For how long after a step.
    static let aimMs: UInt64 = 5000
    /// Which part of a display the window in front covers, if anybody knows. Only where it is, never what it shows.
    @ObservationIgnored public var frontWindow: ((_ display: Int) -> ScreenPart?)?
    /// Lets a new connection carry on the same task. Treated like a password: in memory only, never logged.
    @ObservationIgnored private var resumeToken: JSONValue?
    @ObservationIgnored private var lastPointer: UInt64?
    @ObservationIgnored private var restingPointer = 0
    @ObservationIgnored private var readings: [String: ControlReading] = [:]
    @ObservationIgnored private var checks: [String: TargetCheck] = [:]
    /// The check behind the question on the screen.
    @ObservationIgnored private var asked: TargetCheck?
    @ObservationIgnored private var watching = 0
    /// How many times in a row the control or its window had changed.
    @ObservationIgnored private var changesInARow = 0
    static let mostChanges = 10
    /// The person said yes to this card, and how often a changed one followed for the same step.
    @ObservationIgnored private var agreed: (step: String?, digest: String, reading: ControlReading?)?
    @ObservationIgnored private var lostYeses = 0
    static let mostYeses = 3
    /// A server could draw without end, and every drawing takes time to show.
    static let mostDrawings = 64
    /// The step whose window never stands still. Its card says that the window was not read, and shows nothing that moves.
    @ObservationIgnored private var unsteady: String?
    /// The step that the person has to do, because its control is another one at every look.
    @ObservationIgnored private var leftToPerson: String?
    /// The step whose window has to be read in any case.
    @ObservationIgnored private var needsWindow: String?
    @ObservationIgnored private var names = ControlNames()
    /// Reads the controls that a picture shows, if there is something that can.
    @ObservationIgnored private var lists: ListKeeper?
    /// The bundle of the app that was in front at a time, or now. Nothing if that is not certain, or if it is Maximus.
    @ObservationIgnored public var frontApp: ((_ time: UInt64?) -> String?)?
    /// Called when a password pauses the looking and listening.
    @ObservationIgnored public var onPassword: (() -> Void)?
    /// Somebody spoke while the screen is paused. Nothing of it was sent.
    @ObservationIgnored public var onSpokeInPause: (() -> Void)?
    /// Called before each picture is used, and before the pictures begin again. It may say that the screen is locked, and then
    /// neither happens.
    @ObservationIgnored public var onPicture: (() -> Void)?
    /// Called when the words of a request came back in `unfinished`, because it is too late to send them without the person.
    @ObservationIgnored public var onGivenBack: (() -> Void)?
    /// Called when the pictures ended by themselves. Says whether the person ended them.
    @ObservationIgnored public var onEnded: ((_ byPerson: Bool) -> Void)?
    /// The step the last question was about, and what it said. A core may give every card a new name.
    @ObservationIgnored private var lastQuestion: (step: String?, approval: Approval)?
    /// The step that the person said yes to. If it asks again, something changed in between.
    @ObservationIgnored private var saidYes: String?
    /// The step that the person agreed to aloud, until it begins.
    @ObservationIgnored private var agreedAloud: String?
    @ObservationIgnored private let played: PlayedSound
    /// How often it asked since it had nothing to do.
    @ObservationIgnored private var questions = 0
    @ObservationIgnored private var settling = 0
    /// When the question came, or when the person last wrote something since then.
    @ObservationIgnored private var waitsSince: UInt64 = 0
    /// Nobody reads a card and answers it sooner. A press that comes earlier was meant for what was there before.
    public static let settleMs: UInt64 = 400
    /// Called with the points that the next step needs, and the display, before anything is read there. Nothing in the way of
    /// Maximus's own may stay. Says whether something had to move. Called without points when the work is over.
    @ObservationIgnored public var onAim: ((_ points: [ScreenPoint], _ display: Int) -> Bool)?
    /// Called with the field that Maximus is about to type into. See `ControlReading.field`.
    @ObservationIgnored public var onField: ((CGRect) -> Void)?
    /// The longest time until macOS finds what was below a window that has just moved. Most often it does so at once.
    static let makeWayMs: UInt64 = 150
    static let lookAgainMs: UInt64 = 15
    /// Goes up whenever everything is let go, so checks and results from before are ignored.
    @ObservationIgnored private var round = 0

    public init(
        core: any Core, screen: any ScreenCapturing, microphone: any MicrophoneCapturing, targets: any TargetReading,
        input: any InputPerforming, link: any ServerLink, clock: any SessionClock, destination: String,
        speed: ActionSpeed = .balanced, keyboard: OwnKeyboard = OwnKeyboard(), controls: (any ControlListing)? = nil,
        isTypingPassword: @escaping @MainActor () -> Bool = { false }, hearing: (any WordHearing)? = nil, heardHere: HeardHere? = nil,
        sound: (any SoundLooking)? = nil
    ) {
        let way = hearing != nil ? .everything : heardHere ?? .never
        (self.heardHere, mayBeHeard) = (way, way != .notNow)
        (isHeard, canHear) = (mayBeHeard, mayBeHeard)
        played = PlayedSound(sound, clock: clock)
        self.keyboard = keyboard
        self.isTypingPassword = isTypingPassword
        self.core = core
        self.screen = screen
        mic = microphone
        self.targets = targets
        self.input = input
        self.link = link
        self.clock = clock
        self.destination = destination
        self.speed = speed
        lists = controls.map { lister in
            ListKeeper(lister, clock: clock) { [weak self] in self?.tell(.names(frame: $0, $1)) }
        }
        link.onEvent = { [weak self] in self?.receive($0) }
        screen.onFrame = { [weak self] in self?.receive($0) }
        screen.onFailure = { [weak self] in self?.captureFailed($0) }
        // The last picture is not the newest any more, and a list would tell places that it does not show.
        screen.onMissing = { [weak self] in self?.lists?.forget() }
        mic.onSamples = { [weak self] in self?.receive(samples: $0) }
        mic.onFailure = { [weak self] in self?.microphoneFailed($0) }
        mic.onGap = { [weak self] in
            self?.takeBackYes()
            self?.endSpeech()
            self?.voice.shut()
            self?.ear?.forget()
            self?.early = nil
        }
        voice = VoiceGate(staysHere: hearing != nil)
        ear = hearing.map { hearing in
            Listener(hearing, clock: clock, isDoubtful: { [weak self, played] in played.isAloud || self?.isCardSeen != true }) { [weak self] in self?.heard($0) }
        }
        played.onLook = { [weak self] in self?.followEar() }
    }

    public var words: BarWords {
        // An answer has a place of its own below the bar.
        let isAnswer = (bar == .idle || bar == .listening) && (barText == reply || barText == oldAnswer)
        return BarWords(
            state: bar, text: isAnswer ? "" : barText, transcript: transcript, microphone: microphone, isUnheard: isUnheard, approval: approval,
            atPassword: atPassword, link: linkState, hasAsked: askedAt != nil, isUnfinished: unfinished != nil, reply: reply, trail: trail,
            guiding: guiding)
    }

    /// What the core says about itself, such as that the server does not answer. Empty for everything else.
    public var notice: String { CoreNotice.isOne(barText) ? barText : "" }

    public var looking: Looking {
        // The core says it only to those who chose the live view.
        if isPaused { return .off("Paused. Your screen is not being sent") }
        if let awayWhy { return .off(awayWhy) }
        guard isCapturing else { return sending.why == nil ? .no : .off(sending.text ?? "Your screen is not being sent") }
        if atPassword { return .resting }
        if isTryingAgain { return .off("Your screen could not be read. Trying again. It is not being sent") }
        // Without a server nothing is sent.
        guard linkState != .none, let text = sending.text else { return .yes(destination: destination) }
        return .sending(onward.words(core: text, view: sending.view, isHere: destination == Destination.thisMac.name))
    }

    /// Where the screen goes, short enough to stand next to the eye in the bar.
    public var screenPlace: String { onward.place(destination) }

    public var voiceWords: String { isUnheard ? "No voice" : shownMicrophone.words }

    /// The person wants the microphone on, but it is closed, because the server hears nobody.
    public var isUnheard: Bool { microphone == .off && wantsVoice && !canHear && !hasStoppedStart && !hasFailed }

    /// What the bar shows and switches: what the person chose, also while the server is away and the microphone is closed.
    public var shownMicrophone: MicrophoneState {
        guard microphone == .off, wantsVoice, canHear, !hasStoppedStart, !hasFailed else { return microphone }
        return switch linkState {
        case .connecting, .moving, .tryingAgain, .refused: .waiting
        case .waiting(let wait) where wait.isForAll: .waiting
        case .none, .resting, .connected, .waiting: microphone
        }
    }
    /// A press on it turns it off.
    public var isVoiceOn: Bool { isUnheard || [.on, .resting, .waiting].contains(shownMicrophone) }

    /// Pictures leave, or will again without the person.
    public var canPause: Bool {
        guard !isPaused else { return false }
        // The core names a reason only to those who chose the live view. A server that does not know it never gets one.
        return looking.isOn || isTryingAgain || awayWhy != nil || sending.why.map { $0 != "unsupported" } ?? false
    }

    // MARK: From the person

    public func connect() {
        hasStoppedStart = false
        // Retry is a use like any other.
        if linkState == .waiting(.madeRoom) { return getReady() }
        if !hasFailed { link.connect() }
    }

    /// Works without the server, and even if the core gives no answer.
    public func stop() {
        letGo()
        stopWaiting()
        // Nothing that was asked for is left.
        (askedAt, hasTalked) = (nil, false)
        unfinished = nil
        request.end()
        transcript = ""
        note("You stopped it")
        tell(.stop)
        hush()
        // If the core did not answer, everything it would have ended is ended here.
        if hasFailed { endEverything() }
    }

    /// The server is starting or full, and the person does not want to wait for it any more.
    private func stopWaiting() {
        if linkState == .connecting {
            closeForNobody()
            hasStoppedStart = true
            return link.stopConnecting()
        }
        guard case .waiting(let wait) = linkState, wait.isForAll else { return }
        hasStoppedStart = true
        link.rest()
        hadToWait = false
        // A link that makes a connection for each use has said so.
        if case .waiting = linkState { show(.refused("You stopped waiting for the server. Press Retry to go on.")) }
    }

    public func escape() { tell(.escape) }
    public func resume() {
        pause.carryOn()
        tell(.resume)
        waitForAnswer()
    }

    /// Whether these words are a request. The others are done on this Mac.
    public static func isForServer(_ text: String) -> Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && SimpleRequest(text)?.isDoneByTheApp != true
    }

    public func submit(_ text: String) {
        // Whoever presses Return twice sends their words, and says no yes with the second one.
        if approval != nil { waitForYes() }
        let words = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty else { return }
        switch SimpleRequest(words)?.step {
        case .stop: stop()
        case .clearDrawings: clearDrawings()
        default:
            // Only with nothing under way that the words could belong to. The core looks at that again.
            let simple = isSpare ? simple(words) : nil
            clearReply()
            hasStoppedStart = false
            // What was said during a wait that is over is no reason to ask again for what comes now.
            if case .refused = linkState { hasTalked = false }
            if !hasFailed { link.need(.task) }
            // It takes the place of what was typed before, so only its own age counts.
            if bar == .offline { (askedAt, askedWords) = (clock.nowMs, words) }
            let goesOn = isBusy && bar != .offline
            unfinished = nil
            tell(simple ?? .typed(words))
            pause.sent()
            keyboard.hasDraft = false
            request.add(words, goesOn: goesOn)
            waitForAnswer()
            sentWords += 1
            giveKeyboardBack(of: sentWords, after: Self.keepsKeyboardMs)
        }
    }

    /// Return pressed twice still ends in the bar.
    static let keepsKeyboardMs: UInt64 = 500

    /// The work goes on in the app that was in front, and so can the person. Not while they answer a question or write on.
    private func giveKeyboardBack(of request: Int, after ms: UInt64) {
        clock.at(clock.nowMs + ms) { [weak self] in
            guard let self, request == sentWords, approval == nil, !keyboard.hasDraft else { return }
            // Held down, it would go on in the other app.
            guard !keyboard.isReturnDown() else { return giveKeyboardBack(of: request, after: 100) }
            keyboard.giveUp()
        }
    }

    /// The event for words that are a simple request, with the step that the core may run without the server.
    private func simple(_ words: String, isSpoken: Bool = false) -> CoreEvent? {
        SimpleRequest(words)?.action(front: frontApp?(nil)).map { .simple(words, action: $0, isSpoken: isSpoken) }
    }

    /// The sentence that just ended is a simple request, and the core began it. The server then gets its end without the words.
    private func ranHere(_ words: Listener.Words) -> Bool {
        guard !words.isCut, !speechGoesOn, !isHandling, let event = simple(words.text, isSpoken: true) else { return false }
        beganHere = false
        tell(event)
        return beganHere
    }

    /// The core gives up sooner, and says so on the bar.
    private func waitForAnswer() {
        guard !hasFailed else { return }
        isWaiting = true
        waits += 1
        let mine = waits
        clock.at(clock.nowMs + Self.longestWaitMs) { [weak self] in
            if let self, waits == mine { isWaiting = false }
        }
        sayNeed()
    }

    /// Only for the person's own answer: a press on the card, or words that this app itself recognised or read in its field. Never
    /// for anything that the server says or the screen shows.
    /// - Parameter msAgo: how long ago the key or the button went down. If the Mac was busy, that can be before the question.
    public func answer(_ approval: Approval, yes: Bool, msAgo: UInt64 = 0) {
        guard !yes || (canSayYes && clock.nowMs >= waitsSince + Self.settleMs + msAgo) else { return }
        give(approval, yes: yes)
    }

    /// For an answer in so many words. Writing it starts the wait again, which is for a press that was meant for something else.
    public func answerTyped(_ approval: Approval, yes: Bool) {
        if isRead || !yes { give(approval, yes: yes) }
    }

    private func answerAloud(_ approval: Approval, yes: Bool) {
        // Before the core hears of it, because the step may begin at once.
        agreedAloud = yes ? asked?.id : nil
        answer(approval, yes: yes)
        if self.approval == approval { agreedAloud = nil }
        followEar()
    }

    /// The core takes a yes back when somebody speaks, as long as the step has not begun. This is for when nobody hears any more whether
    /// the person goes on, such as when headphones connect. The speech has to be ended at once.
    private func takeBackYes() {
        guard agreedAloud != nil else { return }
        agreedAloud = nil
        beginSpeech()
        tell(.speech(.started))
    }

    private func give(_ approval: Approval, yes: Bool) {
        guard self.approval == approval else { return }
        // Without the question, because that can hold a message and a name.
        note(yes ? "You said yes" : "You said no")
        saidYes = yes ? asked?.id : nil
        if yes { agreed = (asked?.id, approval.digest, asked.flatMap { readings[$0.id] }) }
        tell(.approval(id: approval.id, digest: approval.digest, yes: yes))
    }

    /// The person's own mouse or keyboard in another app. Never called for events Maximus made.
    public func personUsed(_ source: InputSource) { tell(.userInput(source)) }
    /// The same, with a wait that fits what they did. See `PauseTimes`.
    public func personDid(_ act: PersonAct) {
        pause.used(act)
        // The pointer moves all the time, and changes nothing by that.
        if act != .pointer { link.fresh(from: clock.nowMs) }
    }
    /// The bar's field changed. While it holds words, key and text steps for other apps wait.
    public func draft(isEmpty: Bool) {
        pause.draft(isEmpty: isEmpty)
        keyboard.hasDraft = !isEmpty
    }

    /// The microphone is on without a press, as soon as somebody can hear it. Asks for no connection.
    public func listen() {
        wantsVoice = true
        if case .blocked = microphone { microphone = .off }
        // No server has to say this first.
        if !mayBeHeard, !saidCannotHear { sayCannotHear() }
        listenAgain()
    }

    /// The person's own press.
    public func setMicrophone(on: Bool) {
        (wantsVoice, cameByItself, hasStoppedStart, hasSpoken) = (on, false, false, on)
        // Nobody asks the person to say something again that they no longer want to say.
        if !on {
            (hasTalked, hasMissedWords) = (false, false)
            clearCannotHear()
        }
        // It would be open for nobody, and the bar would say that Maximus is listening.
        if on, !isHeard { return sayCannotHear() }
        if on, case .waiting(let wait) = linkState, wait.isForAll {
            hasTalked = true
            return link.need(.listening)
        }
        if on, isLost {
            link.need(.listening)
            // After a refusal that is a new try, and the first words wait for it. Otherwise it comes on with the connection.
            if isLost { return }
        }
        // Whatever the bar says, mute ends with the microphone off.
        if on { talk() } else { mic.stop() }
        if !on { ear?.expectNewRecogniser() }
        // Resting counts as on: it would come back by itself after the password field.
        guard on != (microphone == .on || microphone == .resting), !on || !hasFailed else {
            // It came on by itself, and this is the wish to connect.
            if on, !hasFailed { link.need(.listening) }
            return
        }
        microphone = on ? (atPassword || isAway ? .resting : .on) : .off
        problem = nil
        if microphone == .on { mic.start() } else { rest() }
        if on { link.need(.listening) }
        sayNeed()
    }

    /// What this Mac needs to turn speech into text is gone, and no sound may leave instead. A task that is under way goes on. Only another
    /// session hears again.
    public func hearNobody() {
        guard mayBeHeard else { return }
        // First, because the server has to know that the sentence is cut.
        closeMicrophone()
        (mayBeHeard, isHeard, canHear, heardHere, hasStoppedHearing) = (false, false, false, .notNow, false)
        if wantsVoice { sayCannotHear() }
    }

    /// The recogniser of the server failed, or works again. The microphone shows it to everybody. Only who speaks is told in words, because
    /// to somebody who types it would look like an error.
    private func serverHears(_ works: Bool) {
        // It is about the sound only, and there is none if this Mac recognises the words.
        guard ear == nil, isReady, mayBeHeard, works != isHeard else { return }
        note(works ? "The server can hear again" : "The server cannot hear right now")
        // The sentence under way is cut before anything else. When the microphone comes back, the rest of it is not sent either.
        if !works { closeMicrophone() }
        (isHeard, canHear, hasStoppedHearing) = (works, works, !works)
        if works { heardAgain() } else if wantsVoice, hasSpoken { sayCannotHear() }
    }

    /// Whatever the server said about hearing was for this connection.
    private func forgetHearing() {
        isHeard = mayBeHeard
        guard hasStoppedHearing else { return }
        (hasStoppedHearing, canHear, saidCannotHear) = (false, mayBeHeard, false)
        if problem == HeardHere.stoppedHearing { problem = nil }
    }

    private func sayCannotHear() {
        saidCannotHear = true
        problem = cannotHear
    }

    private func clearCannotHear() {
        if problem == heardHere.cannotHear || problem == HeardHere.stoppedHearing { problem = nil }
    }

    /// Whether the end of the notice `old` means that somebody hears the person again. It also goes when the connection ends, and then the
    /// microphone only waits for the first word of the next one.
    public func isHeardAgain(after old: String?) -> Bool {
        old == HeardHere.stoppedHearing && problem == nil && microphone == .on && isReady && isHeard
    }

    /// Something other than the person turns it off. It comes back once that is over.
    private func closeMicrophone() {
        guard microphone == .on || microphone == .resting else { return }
        microphone = .off
        rest()
        sayNeed()
    }

    /// The connection is gone, and nobody knows when there is another one.
    private var isLost: Bool {
        switch linkState {
        case .tryingAgain, .refused: true
        default: false
        }
    }

    /// Nobody hears it any more. What the server is needed for stays the same, so that the link goes on trying.
    private func closeForNobody() {
        guard microphone == .on || microphone == .resting else { return }
        if early?.isSpeech == true { hasMissedWords = true }
        microphone = .off
        rest()
    }

    /// Whether anybody hears it, or would after the first word made a connection.
    private var canBeHeard: Bool { isReady ? isHeard : linkState == .resting && canHear }

    /// The microphone comes back by itself, unless the person turned it off.
    private func listenAgain() {
        guard wantsVoice, !hasStoppedStart, microphone == .off, canBeHeard, !hasFailed else { return }
        // Somebody may be in the middle of a sentence.
        voice.shut()
        (early, cameByItself) = (nil, true)
        microphone = .resting
        openAgain()
        sayNeed()
    }

    /// After a password field or a locked screen.
    private func openAgain() {
        guard microphone == .resting, !atPassword, !isAway else { return }
        microphone = .on
        // The person may have been speaking all the time.
        voice.shut()
        if !isRestOfSentence { voice.forgetSentence() }
        mic.start()
    }

    /// The person asked for something, or Maximus works on it. The live view alone is neither.
    public var isBusy: Bool { isCapturing && sending.view != .live || isWaiting || approval != nil || [.listening, .working, .review, .paused].contains(bar) }

    /// Another session can take the place of this one without losing what the person asked for.
    public var isSpare: Bool { !isBusy && askedAt == nil && unfinished == nil }

    /// This Mac turns speech into words, and the server gets no sound.
    public var sendsWords: Bool { ear != nil }

    /// The person opened the bar or began to write. By the time they have said what they want, there is a connection.
    public func getReady() { if !hasFailed { link.need(.soon) } }

    /// The screen was locked or fell asleep, or is back.
    /// - Parameter why: said in the bar for as long as it lasts.
    public func screen(isAway: Bool, why: String? = nil) {
        awayWhy = isAway ? why : nil
        guard isAway != self.isAway else { return }
        let wasBusy = isBusy
        self.isAway = isAway
        if isAway {
            // Nobody sees that it is on. Words from before must not go out when the Mac is back, nor the rest of a sentence
            // without its beginning.
            if microphone == .on { microphone = .resting }
            rest()
            voice.shut()
            // Before the core hears of it: if the connection ends here, the core keeps what it has to say for the next one.
            link.screen(isAway: true)
            link.drop(.away)
            tellScreen()
        } else {
            tellScreen()
            // Nothing connects again without a core that works.
            if !hasFailed { link.screen(isAway: false) }
            openAgain()
            sayNeed()
        }
        guard isAway, wasBusy else { return }
        problem = (why == nil ? "The screen was locked or went to sleep" : "Maximus cannot tell whether the screen is locked") + ", so Maximus stopped. Please ask again."
    }

    /// No picture leaves until the person goes on, not even for a request.
    public func pauseScreen(_ on: Bool) {
        guard on != isPaused else { return }
        isPaused = on
        if !on { problem = nil }
        // Whoever pauses does not wait for a server either, and nothing that waited for it may begin later.
        if on, case .waiting(let wait) = linkState, wait.isForAll { stop() }
        if on {
            // The core drops what was typed. It does not know of words that were said before there was a connection.
            (askedAt, hasTalked) = (nil, false)
            if bar == .offline, early?.isSpeech == true { hush() }
            // The beginning was sent, but the end is not.
            endSpeech()
            ear?.forget()
            if voice.isMidSentence { voice.shut() }
        } else if voice.isMidSentence {
            voice.shut()
        }
        if knowsScreen { note(on ? "The pictures of your screen are paused" : "The pictures of your screen go on") }
        tellScreen()
    }

    private func tellScreen() {
        knowsScreen = true
        tell(.screen(paused: isPaused, available: !isAway))
    }

    /// The bar, which says that the screen is sent, came or went.
    public func sendingIsShown(_ isShown: Bool) {
        guard isShown != self.isShown else { return }
        self.isShown = isShown
        turnScreen()
        if !isShown { link.drop(.requestOver) }
    }

    /// The bar with the card came or went, for example because it was minimised or something else covers it. Nobody agrees to what they
    /// do not see. When it is back, it has to be read first.
    public func card(isSeen: Bool) {
        guard isSeen != isCardSeen else { return }
        isCardSeen = isSeen
        if !isSeen { (canSayYes, read) = (false, nil) } else if approval != nil { waitForYes() }
        followEar()
    }

    /// The core decides whether pictures may be sent at all. The app can always send less.
    private func turnScreen() {
        let on = isCapturing && isShown && !atPassword && !isAway && !isTryingAgain
        guard on != isScreenOn else { return }
        isScreenOn = on
        lists?.forget()
        if !on { pictures = pictures.withoutSketches }
        if on { screen.start() } else { screen.stop() }
    }

    /// Asks for a whole new picture, because the server may never get the last one, or should not have it any more. The system
    /// gives none by itself while nothing changes.
    public func lookAfresh() {
        guard isScreenOn, !looksAfresh else { return }
        looksAfresh = true
        clock.at(clock.nowMs) { [weak self] in
            guard let self else { return }
            looksAfresh = false
            guard isScreenOn else { return }
            lists?.forget()
            screen.stop()
            screen.start()
        }
    }

    /// What the server is needed for, as far as the bar shows it. Without a connection, the bar knows nothing about it.
    private func sayNeed() {
        // The core has not heard yet that somebody else has the place, and only the person may ask for it again.
        guard bar != .offline, !hasFailed, linkState != .waiting(.madeRoom) else { return }
        link.need(isBusy ? .task : microphone == .on || microphone == .resting ? .listening : .nothing)
    }

    /// Whoever presses Talk is heard at once. But if they muted in the middle of a sentence a moment ago, this may be the
    /// rest of it, and "delete it" is not what "do not delete it" meant.
    private func talk() {
        switch microphone {
        // Nothing was heard since the password field took the focus, so the gate stays as it is.
        case .resting: break
        case .on: if !voice.isMidSentence { begin() }
        case .off, .waiting, .blocked: if isRestOfSentence { voice.shut() } else { begin() }
        }
    }

    /// The microphone went off in the middle of a sentence a moment ago.
    private var isRestOfSentence: Bool { sentenceCutAt.map { clock.nowMs < $0 + Self.sentenceMs } ?? false }

    private func begin() {
        voice.open()
        early = newWords
    }

    private var newWords: EarlyWords { EarlyWords(before: ear == nil ? SoundBefore.sent : SoundBefore.here) }

    /// The server hears nothing more, so nobody else will say that the sentence is over.
    private func rest() {
        takeBackYes()
        ear?.forget()
        if hasHeard { sentenceCutAt = voice.isMidSentence ? clock.nowMs : nil }
        (hasHeard, early) = (false, nil)
        mic.stop()
        endSpeech()
        ends.forget()
    }

    /// Whatever was being said belongs to the request that ended here. The rest of it opens nothing and is not sent. The
    /// microphone stays on, so that the person can speak again, and the bar shows that.
    private func hush(byStop: Bool = true) {
        // The server drops the rest of the sentence at Stop. Nothing may follow it.
        spoken = nil
        endSpeech()
        ends.forget()
        voice.shut(byStop: byStop)
        ear?.forget()
        early = nil
        link.drop(.stopped)
        lookAfresh()
    }

    /// - Parameter isCut: the server did not say that the person was done, so "don't" may have been the next word.
    private func endSpeech(isCut: Bool = true) {
        guard isSpeaking else { return }
        isSpeaking = false
        sayEnd(isCut: isCut)
        if !transcript.isEmpty { request.add(transcript, goesOn: speechGoesOn) }
        transcript = ""
        let end = ends.end(isCut: isCut)
        tell(.speech(.ended, isCut: end.isCut, isUnsure: end.isUnsure))
    }

    /// What this Mac understood. It takes the place of the server's own words, which mean nothing then.
    private func heard(_ news: Listener.News) {
        switch news {
        case .began(let name):
            (spoken, agreedAloud) = ((name, epoch, nil), nil)
            beginSpeech()
            tell(.speech(.started))
        case .words(let words):
            guard isSpeaking else { return }
            // Words that may still be a simple request wait for their end. They leave with the next ones, or at the end.
            // Never words that take something back: the server stops old work on those at once. See `SimpleRequest.takesBack`.
            if !speechGoesOn, SimpleRequest.mayBecome(words.text) { spoken?.last = words } else { send(words, isLast: false) }
            transcript = words.text
            tell(.speech(.partial))
            _ = stopsAloud(words, isOver: false)
        case .over(let words):
            guard isSpeaking, !stopsAloud(words, isOver: true) else { return }
            spoken?.last = ranHere(words) ? Listener.Words(sentence: words.sentence, text: "", words: [], isCut: false) : words
            transcript = words.text
            endSpeech(isCut: words.isCut)
            // What follows a sentence that was heard whole is no rest of it. It may be a "stop".
            if words.isUnclear { problem = Self.sayAgain } else if words.isCut { brokeOff(isLost: words.text.isEmpty) }
        case .lost: brokeOff(isLost: true)
        case .answer(let approval, let yes): answerAloud(approval, yes: yes)
        }
    }

    /// Whether the person said "stop" and nothing else while there was work, so that all is stopped now. See `StopWord`.
    private func stopsAloud(_ words: Listener.Words, isOver: Bool) -> Bool {
        stopWord.heard(words.text, words: words.words, isOver: isOver, atWork: speechGoesOn) { [weak self] in self?.spoken?.name == words.sentence }
    }

    /// The recogniser gave up. What is still being said is the rest of a sentence, and could mean the opposite of the whole one.
    private func brokeOff(isLost: Bool) {
        let hadMore = ear?.hasMore == true
        ear?.forget()
        if voice.isMidSentence { voice.shut() }
        if isLost || hadMore { problem = Self.sayAgain }
    }

    private static let sayAgain = "Maximus could not turn that into text. Please say it again, or type it."

    /// Only the words that left before, so that nothing from after a password field got the focus goes along.
    private func sayEnd(isCut: Bool) {
        guard let spoken else { return }
        let last = spoken.last ?? Listener.Words(sentence: spoken.name, text: "", words: [], isCut: isCut)
        send(last, isLast: true, isCut: isCut)
        self.spoken = nil
    }

    private func send(_ words: Listener.Words, isLast: Bool, isCut: Bool = false) {
        spoken?.last = words
        guard let spoken, isReady, isHeard else { return }
        link.send(track: "maximus.words", payload: words.message(epoch: spoken.epoch, isLast: isLast, isCut: isCut))
    }

    /// For words that were not sent and are not kept.
    public func askToSayAgain() { problem = "Maximus sees your screen again. Please say that again." }

    public func toggleMicrophone() { setMicrophone(on: !isVoiceOn) }

    /// While a password field has the focus, Maximus neither looks nor listens.
    public func passwordField(focused: Bool) {
        guard focused != atPassword else { return }
        atPassword = focused
        if focused {
            // Before anything else, because dropping can end the connection, and that ends the looking.
            turnScreen()
            onPassword?()
            link.drop(.password)
            // The core would send the last place with the next request, also while the password is being typed.
            tell(.pointer(nil, display: 1))
            // Typing that is under way must not go on into it.
            input.releaseAll()
            if microphone == .on {
                microphone = .resting
                rest()
            }
        } else {
            turnScreen()
            openAgain()
        }
    }

    /// The person hid an app. The last picture may still show it, and the pointer may rest on it.
    public func appsHidden() {
        lists?.forget()
        detailRound += 1
        link.drop(.appHidden)
        lookAfresh()
        pointer(at: nil, display: 1)
    }

    public func remove(drawing id: String) { drawings.removeAll { $0.id == id } }
    public func clearDrawings() { drawings = [] }
    public func clearReply() {
        if !reply.isEmpty { oldAnswer = reply }
        reply = ""
    }
    public func clearProblem() { problem = nil }
    public func clearUnfinished() {
        unfinished = nil
        clearReply()
    }
    public func clearMemory() {
        lists?.forget()
        pictures = pictures.withoutSketches
        tell(.clearMemory)
        // The server has just deleted its pictures.
        lookAfresh()
    }

    public func apply(_ settings: AppSettings) {
        (speed, idleMs) = (settings.actionSpeed, settings.requestIdleMs)
        keyboard.keeps = settings.keepFocus
        tell(.settings(settings.core))
    }

    /// Ends everything before the app switches backends or quits.
    public func shutDown() {
        // First, or dropping what waits would make a new connection only to end it.
        link.onEvent = nil
        link.disconnect()
        stop()
        setMicrophone(on: false)
        // Stop does not end the live view, and the core hears nothing more.
        capture(Sending())
    }

    // MARK: From the server and the computer

    private func receive(_ event: ServerEvent) {
        switch event {
        case .connection(let up):
            // What is said meanwhile is lost. The rest of that sentence could mean the opposite of the whole one.
            isReady = false
            pictureNumbers = PictureNumbers(sends: pictureNumbers.sends, rate: pictureNumbers.rate)
            if !up {
                forgetHearing()
                onward = .notSaid
                serverRevisions = nil
                endSpeech()
                ear?.forget()
                if early == nil { voice.shut() }
            }
            if !knowsScreen { tellScreen() }
            tell(.connection(up: up, resume: up ? resumeToken : nil, to: up ? destination : nil))
            if up, hasMoreTime {
                hasMoreTime = false
                tell(.settings(["request_idle_ms": .number(Double(idleMs))]))
            }
            // Words wait until the server has said that it takes them.
            if up, ear == nil, let words = early?.samples {
                early = nil
                if microphone == .on, bar != .offline, !words.isEmpty { link.send(samples: words) }
            }
        case .ready(let message):
            guard var fields = message.object else { return }
            resumeToken = fields.removeValue(forKey: "resume")
            let (hears, takesWords) = (fields.removeValue(forKey: "voice")?.bool ?? true, fields.removeValue(forKey: "words")?.bool ?? false)
            forgetHearing()
            isHeard = mayBeHeard && (ear == nil ? hears : takesWords)
            (isReady, canHear) = (true, isHeard)
            onward = Onward(fields.removeValue(forKey: "hosted"))
            serverRevisions = ServerRevisions(revisions: fields.removeValue(forKey: "revisions"), runtime: fields["runtime"])
            takesDetail = fields.removeValue(forKey: "detail")?["bytes"]?.number != nil
            if let runtime = fields.removeValue(forKey: "runtime")?.object { logger.notice("the server runs semafore \(runtime["semafore"]?.string ?? "?", privacy: .public): \(runtime["rate"]?.int ?? 0) pictures a second, of at most \(runtime["bytes"]?.int ?? 0) bytes, changed areas \(runtime["areas"]?.bool ?? false)") }
            // For the connection, which makes the pictures ready.
            fields["picture"] = nil
            if !isHeard {
                closeMicrophone()
                if wantsVoice, !saidCannotHear { sayCannotHear() }
            }
            tell(.ready(.object(fields)))
            if isHeard { heardAgain() }
            if let words = early, let ear {
                early = nil
                if isHeard, microphone == .on, bar != .offline { ear.take(words.samples, isSpeaking: words.isSpeech, isSure: words.isSpeech) }
            }
        case .task(let message):
            if ["done", "failed", "ignored"].contains(message["state"]?.string) { isWaiting = false }
            guiding = guiding.after(message, epoch: epoch)
            tell(.task(message))
            settle(message)
        case .action(let message):
            request.trail.proposed(message)
            tell(.action(message))
        case .say(let message):
            guiding = guiding.told(message, epoch: epoch)
            tell(.say(message))
        case .seen(let message): tell(.seen(message))
        case .look(let message): look(closer: message)
        case .speed(let message):
            guard message["v"]?.int == 1, message["epoch"]?.int == epoch, let counted = pictureNumbers.counted(message) else { return }
            pictureNumbers = counted
        case .voice(let works): serverHears(works)
        case .link(let state): if !hasFailed { show(state) }
        case .problem(let words): problem = words
        case .sentenceOver where ear != nil, .speech where ear != nil: break
        case .sentenceOver(let sentence, let isCut):
            if let isCut = ends.over(sentence, isCut: isCut, isSpeaking: isSpeaking) { tell(.speechComplete(isCut: isCut)) }
        case .speech(let state, let text, let sentence):
            // Since the stop no sound was sent, so words can only be from before it.
            guard microphone == .on, !voice.isShut else { return }
            if state == .started { beginSpeech() }
            // The rest of a sentence that Stop or mute cut off opens nothing and shows nothing.
            guard isSpeaking else { return }
            if state == .ended { return endSpeech(isCut: false) }
            if state == .partial { ends.words(of: sentence) }
            transcript = text
            tell(.speech(state))
        }
    }

    private func beginSpeech() {
        clearReply()
        unfinished = nil
        speechGoesOn = isBusy
        (isSpeaking, hasSpoken) = (true, true)
        ends.begin()
    }

    private func heardAgain() {
        saidCannotHear = false
        clearCannotHear()
        if hasMissedWords, wantsVoice { problem = "Maximus is connected now. Please say that again." }
        hasMissedWords = false
        listenAgain()
    }

    /// The server is done with a request. If it gave up, the bar says which one it was.
    private func settle(_ task: JSONValue) {
        guard task["epoch"]?.int == epoch else { return }
        let ask = task["ask"]?.int
        switch task["state"]?.string {
        case "ignored": request.ignored(ask)
        case "failed":
            guard let words = request.failed(ask), !isSpeaking else { return }
            unfinished = words
            request.end()
        case "done": if request.failed(ask) != nil { request.end() }
        default: break
        }
    }

    private func show(_ state: LinkState) {
        guard state != linkState else { return }
        let before = linkState
        linkState = state
        switch state {
        case .connected: endWait()
        // After a refusal, the core still keeps what was typed. If the server was starting for minutes, that is old by the next try.
        case .resting, .none: (hadToWait, askedAt, hasTalked) = (false, nil, false)
        default: break
        }
        switch state {
        case .none, .moving: break
        case .resting:
            note("Maximus is not used, so there is no connection")
            let wasBusy = isBusy
            // First, so that the core keeps `stop` and how the steps ended for the next connection. This one is over.
            receive(.connection(up: false))
            if wasBusy { stop() }
            // The microphone stays on, and the next word makes a connection. Until then no sound leaves this Mac.
            (early, hasMissedWords) = (nil, false)
            voice.shut()
            listenAgain()
        case .connecting: note("Connecting to the server")
        case .connected: note("Connected to the server")
        case .tryingAgain(let why):
            note("No connection. \(why). Trying again")
            closeForNobody()
        case .waiting(let wait):
            if case .waiting = before {} else { note(wait.words) }
            hadToWait = wait.isForAll
            guard microphone == .on || microphone == .resting else { return }
            guard wait.isForAll else {
                closeMicrophone()
                return problem = "Somebody else needed the place, so the microphone is off. Press Talk to go on."
            }
            // Nobody hears it for minutes.
            hasTalked = hasTalked || !cameByItself
            closeMicrophone()
        case .refused(let why):
            note("Not connected. \(why)")
            closeForNobody()
        }
    }

    /// What was asked for minutes ago must not begin now, when the person may be doing something else.
    private func endWait() {
        let age = askedAt.map { clock.nowMs - $0 }
        let isOld = age.map { $0 >= Self.freshMs } ?? false
        let talked = hadToWait && hasTalked
        (hadToWait, askedAt, hasTalked) = (false, nil, false)
        if let age, !isOld {
            // No more than that, so what the person asked for before it still ends.
            if age >= UInt64(idleMs) {
                hasMoreTime = true
                tell(.settings(["request_idle_ms": .number(Double(age + 1))]))
            }
            waitForAnswer()
        }
        guard isOld || talked else { return }
        // Before the core hears of the connection, or it would send what it kept.
        if isOld {
            stop()
            request.trail.ending = .notSent
            unfinished = askedWords
            onGivenBack?()
        }
        problem = "Maximus is ready now. Please ask again."
    }

    private func receive(_ frame: CapturedFrame) {
        onPicture?()
        guard isCapturing, !isAway, isShown, mayLookAndListen(), !hasFailed else { return }
        var frame = frame
        let now = clock.nowMs
        pictures = pictures.adding(frame, at: min(frame.takenAt ?? now, now))
        if let taken = frame.takenAt, let ended = stepEndedAt { frame.isLate = taken <= ended }
        frame.focus = focus(on: frame.display)
        tell(.frame(frame.number, display: frame.display, app: frame.takenAt.flatMap { frontApp?($0) }))
        if frame.display != 1 {
            sendMarked("maximus.screen", ["frame": .number(Double(frame.number)), "display": .number(Double(frame.display))])
        }
        link.send(frame)
        lists?.received(frame.number, display: frame.display, takenAt: frame.takenAt)
    }

    // MARK: A sharp view of a part

    /// The same conditions as for a picture.
    private func maySeeScreen() -> Bool { isCapturing && !isAway && isShown && mayLookAndListen() && !hasFailed }

    /// The server asks for a part of the screen with every pixel. Anything that is no such question is ignored.
    private func look(closer message: JSONValue) {
        let number = { (field: String) in message[field]?.number.flatMap { $0.isFinite ? $0 : nil } }
        guard takesDetail, message["v"]?.int == 1, message["epoch"]?.int == epoch, let display = message["display"]?.int, display >= 1,
            let name = message["look"]?.string, !name.isEmpty, name.count <= 64,
            let x = number("x"), let y = number("y"), let width = number("w"), let height = number("h"),
            width > 0, height > 0, width <= Self.mostDetail, height <= Self.mostDetail,
            let part = ScreenPart(x: x, y: y, width: width, height: height).onDisplay
        else { return }
        showSharply(part, on: display, look: name)
    }

    private func showSharply(_ part: ScreenPart, on display: Int, look: String?) {
        let now = clock.nowMs
        guard takesDetail, maySeeScreen(), lastDetail.map({ now >= $0 + Self.detailGapMs }) ?? true else { return }
        lastDetail = now
        detailRound += 1
        let mine = detailRound
        screen.detail(of: part, display: display) { [weak self] image in
            // It took a moment. What may be seen can have changed since.
            guard let self, let image, detailRound == mine, maySeeScreen() else { return }
            let frame = pictures.newest(by: clock.nowMs) ?? 0
            link.send(CapturedDetail(image: image, display: display, part: part, frame: frame, look: look))
        }
    }

    /// What matters most in a picture of this display: where the last step was aimed, and then the window in front.
    private func focus(on display: Int) -> [ScreenPart] {
        let aimed = aim.flatMap { $0.display == display && clock.nowMs < $0.until ? $0.parts : nil } ?? []
        return aimed + [frontWindow?(display)].compactMap(\.self)
    }

    private func receive(samples: [Float]) {
        guard microphone == .on, mayBeHeard, mayLookAndListen(), !hasFailed else { return }
        hasHeard = true
        ear?.lookForNewRecogniser()
        let allowed = voice.pass(samples)
        // Before anything else, because the first words would also make a connection.
        if isPaused {
            early = nil
            guard !allowed.isEmpty, voice.isSpeaking else { return }
            voice.shut()
            onSpokeInPause?()
            return
        }
        guard bar != .offline, ear == nil || isReady else {
            // The gate only opens for speech. It is the person's wish to connect, as a press on Talk is.
            if linkState == .resting, early == nil {
                // Until then the gate goes on listening for the quiet before it.
                if allowed.isEmpty { return }
                (early, cameByItself) = (newWords, false)
                link.need(.listening)
            }
            // The server is about to say whether it takes words.
            if ear != nil, bar != .offline, early == nil { early = newWords }
            // The same for a sentence that begins without a connection, unless all of it can wait for one.
            if early?.keep(allowed, isSpeech: voice.isMidSentence, most: ear == nil ? EarlyWords.most : EarlyWords.mostHere) != true {
                if early != nil { hasMissedWords = true }
                early = nil
                voice.shut()
            }
            return
        }
        early = nil
        guard !allowed.isEmpty else { return }
        if let ear {
            // "Yes ... but change the time." The step begins in a moment, so nobody waits until it is surely no knock. If it is one, the
            // person is asked once more.
            let isSure = voice.isSurelySpeaking || agreedAloud != nil && voice.isSpeaking
            ear.take(allowed, isSpeaking: voice.isSpeaking, isSure: isSure, quietMs: voice.quietMs)
        } else {
            link.send(samples: allowed)
        }
    }

    private func mayLookAndListen() -> Bool {
        if !atPassword, isTypingPassword() { passwordField(focused: true) }
        return !atPassword
    }

    /// Where the person's own pointer is, so the server can tell what "this one" means. At most 20 a second, and
    /// once more when it comes to rest. The core always knows it, so that it can tell where the pointer rested before the
    /// person spoke. Nothing for `point` means that the place must not be known, such as over an app that the person hid.
    public func pointer(at point: ScreenPoint?, display: Int) {
        let now = clock.nowMs
        restingPointer += 1
        let mark = restingPointer
        clock.at(now + 50) { [weak self] in
            guard let self, restingPointer == mark else { return }
            lastPointer = clock.nowMs
            sendPointer(point, display, at: now)
        }
        guard lastPointer.map({ now >= $0 + 50 }) ?? true else { return }
        lastPointer = now
        sendPointer(point, display, at: now)
    }

    private func sendPointer(_ point: ScreenPoint?, _ display: Int, at ms: UInt64) {
        let isKnown = mayLookAndListen()
        tell(.pointer(isKnown ? point : nil, display: display))
        guard let point, isKnown, isCapturing, bar != .offline else { return }
        sendMarked(
            "maximus.pointer",
            [
                "at": .number(Double(ms)), "display": .number(Double(display)), "x": .number(point.x.rounded()),
                "y": .number(point.y.rounded()),
            ])
    }

    /// For the few messages the app writes itself. Everything else comes from the core.
    private func sendMarked(_ track: String, _ fields: [String: JSONValue]) {
        link.send(track: track, payload: .object(fields.merging(["v": 1, "epoch": .number(Double(epoch))]) { $1 }))
    }

    private func captureFailed(_ failure: CaptureFailure) {
        // The connection may still have the last picture.
        link.drop(.requestOver)
        switch failure.kind {
        case .ended: endPictures(failure.reason, byPerson: true)
        case .lasting: endPictures(failure.reason, byPerson: false)
        case .passing:
            // At a lock, the pictures can end before anybody told of it. They come back by themselves after it.
            onPicture?()
            if !isAway { tryAgain(orSay: failure.reason) }
        }
    }

    private func tryAgain(orSay reason: String) {
        let now = clock.nowMs
        if now > failedAt + Self.calmMs { failures = 0 }
        failedAt = now
        guard isCapturing, failures < Self.tryAfterMs.count else { return endPictures(reason, byPerson: false) }
        let wait = Self.tryAfterMs[failures]
        failures += 1
        tries += 1
        let mine = tries
        isTryingAgain = true
        turnScreen()
        note("Your screen could not be read. Trying again")
        clock.at(now + wait) { [weak self] in
            guard let self, tries == mine, isTryingAgain else { return }
            onPicture?()
            // A lock ends the try as well.
            guard isTryingAgain else { return }
            isTryingAgain = false
            turnScreen()
        }
    }

    private func forgetFailures() {
        tries += 1
        failures = 0
        isTryingAgain = false
    }

    private func endPictures(_ reason: String, byPerson: Bool) {
        let wasLive = sending.view == .live
        forgetFailures()
        isCapturing = false
        turnScreen()
        // A request ends by itself, and the next one tries again. The live view would stay without pictures and say nothing.
        if wasLive || byPerson { pauseScreen(true) }
        problem = reason
        onEnded?(byPerson)
    }

    private func microphoneFailed(_ reason: String) {
        rest()
        microphone = .blocked(reason)
        problem = reason
    }

    // MARK: The core

    private func tell(_ event: CoreEvent) {
        waiting.append(event)
        guard !isHandling else { return }
        isHandling = true
        defer { isHandling = false }
        while !waiting.isEmpty {
            let next = waiting.removeFirst()
            guard !hasFailed else { continue }
            // Words that were waiting when the sentence was cut off.
            if next == .speech(.partial), !isSpeaking { continue }
            do {
                let effects = try core.handle(next, nowMs: clock.nowMs)
                if case .targetChecked(let id, _, _, _, _, _) = next, effects.contains(where: \.isQuestion) { asked = checks[id] }
                if case .simple = next { beganHere = effects.contains(where: \.beginsHere) }
                effects.forEach(carryOut)
                if case .say(let message) = next { hearAgain(message) }
                if isFailure(effects) { fail("The safety core stopped working") }
            } catch {
                fail("The safety core gave an answer that could not be read: \(error)")
            }
        }
        sayNeed()
    }

    /// A core that failed inside says so in the bar's state.
    private func isFailure(_ effects: [CoreEffect]) -> Bool {
        effects.contains { if case .bar(.failed, _) = $0 { true } else { false } }
    }

    private func fail(_ reason: String) {
        hasFailed = true
        endEverything()
        link.disconnect()
        linkState = .none
        note(reason)
    }

    private func carryOut(_ effect: CoreEffect) {
        switch effect {
        case .checkTarget(let check): look(at: check)
        case .perform(let id, let action): perform(id, action)
        case .draw(let action):
            drawings.removeAll { $0.id == action.id }
            drawings = (drawings + [Drawing(action: action)]).suffix(Self.mostDrawings)
        case .clear(let ids):
            drawings.removeAll { ids?.contains($0.id) ?? true }
        case .releaseAll:
            isWaiting = false
            letGo()
        case .approvalShow(let approval):
            guard wasWindowRead(), !asksForEver(approval) else { return }
            if let why = approval.notAsRequested { logger.notice("a message that was asked for needs a yes: \(why, privacy: .public)") }
            show(approval)
            watchQuestion()
        case .approvalHide(let id): if approval?.id == id { noQuestion() }
        case .bar(let state, let text):
            isWaiting = false
            show(state, text)
        case .say(let text): reply = text
        case .capture(let next): capture(next)
        case .send(let track, let payload):
            if track == "maximus.result" {
                request.trail.ended(payload)
                explain(payload)
                if payload["id"]?.string == agreedAloud { agreedAloud = nil }
            }
            if let ask = payload["ask"]?.int { request.number(ask) }
            link.send(track: track, payload: payload)
            // From here on the server counts only new pictures, also if they never stopped. If they start now, one comes anyway.
            if track == "maximus.view", payload["view"] != "off" { lookAfresh() }
        case .epoch(let number):
            // Every stop gives a new number, also one that the core decided on, such as Escape twice.
            if number != epoch {
                isWaiting = false
                request.end()
                agreedAloud = nil
                // The first number comes with the first connection, and nothing was stopped.
                hush(byStop: epoch != 0)
                names.forget()
            }
            epoch = number
        case .wake(let at): clock.at(at) { [weak self] in self?.tell(.tick) }
        }
    }

    private func noQuestion() {
        (approval, read) = (nil, nil)
        ear?.ask(nil)
        followEar()
    }

    /// The card says that a yes can be said only as long as that is so. The recogniser can end and come back meanwhile, and a video
    /// can begin.
    private func followEar() {
        played.watch(ear != nil && microphone == .on && (approval != nil || agreedAloud != nil))
        let can = ear?.canBeOffered == true && !played.isAloud && isCardSeen
        if can != canHearYes { canHearYes = can }
    }

    private func show(_ next: Approval) {
        guard next != approval else { return }
        let isSameStep = lastQuestion?.step == asked?.id && asked != nil
        if !isSameStep { changesInARow = 0 }
        let isSame = isSameStep && lastQuestion.map { next.asksTheSame(as: $0.approval) } == true
        let isLostYes = isSameStep && saidYes == asked?.id
        approvalChanged = isSameStep && (!isSame || isLostYes)
        (saidYes, agreedAloud) = (nil, nil)
        lastQuestion = (asked?.id, next)
        questions += 1
        let kind = !isSameStep ? "new" : isLostYes ? "again after a yes" : isSame ? "same words" : "changed"
        logger.notice("question \(self.questions): \(kind, privacy: .public), with \(next.lines.map(\.name).joined(separator: ", "), privacy: .public)")
        // Something else in the window changed. The person reads the same as a moment ago, so nothing has to begin again. If it
        // was gone, a click can be meant for what was behind it.
        let goesOn = isSame && !isLostYes && canSayYes && approval != nil
        read = goesOn && isRead ? next : nil
        approval = next
        followEar()
        // An answer that was begun for the one before still does not count, because this one has another digest.
        if goesOn { listen(for: next) } else { waitForYes() }
    }

    /// Someone who writes in the bar while a question is there, or comes, is not answering it.
    public func personTyped() {
        if approval != nil { waitForYes() }
    }

    /// A press or a word that comes right now was meant for something else.
    private func waitForYes() {
        canSayYes = false
        waitsSince = clock.nowMs
        settling += 1
        let (turn, question) = (settling, approval)
        ear?.ask(nil)
        clock.at(clock.nowMs + Self.settleMs) { [weak self] in
            guard let self, settling == turn else { return }
            if isCardSeen { (canSayYes, read) = (true, approval) }
            // Out of sight, only a no counts.
            if let question, approval == question { listen(for: question) }
        }
    }

    /// From now on, what the person says can be the answer.
    private func listen(for question: Approval) {
        voice.forgetSound()
        ear?.ask(question)
    }

    private func show(_ state: BarState, _ text: String) {
        if state == .idle { (questions, guiding) = (0, Guiding()) }
        // The end of a connection that nobody used is no loss, and the log has it already.
        let isResting = state == .offline && linkState == .resting
        if state != bar || text != barText, state != .idle, !isResting { note(text.isEmpty ? state.rawValue.capitalized : text) }
        // Otherwise the words are about the bar itself, such as a lost connection.
        if state == .working || state == .listening || state == .idle, !CoreNotice.isOne(text) {
            if text != oldAnswer { oldAnswer = "" }
            // With nothing running, the words on the bar are the answer, so they stay until the next request.
            if state == .idle, !text.isEmpty, oldAnswer.isEmpty { reply = text }
        }
        bar = state
        barText = text
        if state == .idle || state == .offline || state == .failed {
            cursor = nil
            _ = onAim?([], 1)
        }
    }

    /// The core gives the bar only when it changes, so the same answer to another request changes nothing there.
    private func hearAgain(_ message: JSONValue) {
        let again = oldAnswer
        guard !again.isEmpty, message["text"]?.string == again, message["epoch"]?.int == epoch else { return }
        oldAnswer = ""
        if bar == .idle { reply = again }
    }

    /// The cursor travels first and the control is read on arrival, so the click follows the check at once.
    private func look(at check: TargetCheck) {
        // The keys would go into the person's draft, or the bar would have to give up the keyboard under their hands.
        if check.point == nil, check.app == nil, pause.holdsKeys() { return }
        let started = round
        var delay: UInt64 = 0, hasMoved = false
        if let point = check.point {
            delay = speed.travelMs
            cursor = OwnCursor(point: point, display: check.display, travelMs: delay, clicks: cursor?.clicks ?? 0)
            screen.show(display: check.display)
            let parts = ([point] + [check.end].compactMap(\.self)).map { ScreenPart(around: $0, reach: Self.aimReach) }
            aim = (check.display, point, parts, clock.nowMs + Self.aimMs)
            hasMoved = onAim?([point] + [check.end].compactMap { $0 }, check.display) == true
        }
        let mayBeInTheWay = hasMoved ? clock.nowMs + max(delay, Self.makeWayMs) : 0
        clock.at(clock.nowMs + delay) { [weak self] in
            guard let self, round == started else { return }
            // Keys go to whatever has the keyboard, and that must not be Maximus's own bar. Only now and not while a
            // question waits, because the person may be answering it with the keyboard.
            if check.point == nil, check.app == nil { keyboard.giveUp() }
            var check = check
            check.needsWindow = check.id == needsWindow
            read(check, mayBeInTheWay: mayBeInTheWay)
        }
    }

    /// As long as macOS still finds the bar there, which has moved away, this looks again.
    private func read(_ check: TargetCheck, mayBeInTheWay until: UInt64) {
        let started = round
        lists?.hold(true)
        targets.read(check) { [weak self] reading in
            guard let self, round == started else { return }
            lists?.hold(false)
            if reading.at.own || reading.to?.own == true, clock.nowMs < until {
                return clock.at(clock.nowMs + Self.lookAgainMs) { [weak self] in
                    if let self, round == started { read(check, mayBeInTheWay: until) }
                }
            }
            checks = [check.id: check]
            if check.point == nil, !reading.at.own, let field = reading.field { onField?(field) }
            tellRead(check, reading)
        }
    }

    private func tellRead(_ check: TargetCheck, _ reading: ControlReading) {
        let reading = steadied(reading, for: check.id)
        readings[check.id] = reading
        let given = ReadingNames(element: names.name(for: reading.identity), end: names.name(for: reading.endIdentity))
        let moved = pictures.hasMoved(since: check.frame, display: check.display, [check.point, check.end].compactMap { $0 })
        tell(.targetChecked(id: check.id, check: check.check, reading, given, front: frontApp?(nil), moved: moved))
    }

    private func steadied(_ reading: ControlReading, for id: String) -> ControlReading {
        guard id == unsteady || id == leftToPerson else { return reading }
        var steady = reading.withoutWindow
        // The core asks about no control that has no name.
        if id == leftToPerson { (steady.identity, steady.endIdentity) = (nil, nil) }
        return steady
    }

    /// If only the window moves, the card can leave it out. If the control does, nobody can tell what a yes would be for.
    private func giveUp(_ id: String, _ now: ControlReading, after before: ControlReading?) {
        if id != unsteady, now.withoutWindow == before?.withoutWindow { unsteady = id } else { leftToPerson = id }
    }

    /// Most clicks on a group or a word need no yes, so its window was not read. This one does: the core is told, which
    /// makes it look again, and that look reads the window.
    private func wasWindowRead() -> Bool {
        guard let asked, var reading = readings[asked.id], reading.skippedWindow else { return true }
        needsWindow = asked.id
        reading.isIncomplete = true
        tellRead(asked, reading)
        return false
    }

    /// If what a step would do changes after every yes, no yes will ever count. The core is told less of it then.
    private func asksForEver(_ next: Approval) -> Bool {
        guard let asked, let reading = readings[asked.id] else { return false }
        if lastQuestion?.step != asked.id { lostYeses = 0 }
        let before = agreed?.reading
        if let agreed, agreed.step == asked.id, agreed.digest != next.digest { lostYeses += 1 }
        agreed = nil
        guard lostYeses >= Self.mostYeses else { return false }
        lostYeses = 0
        giveUp(asked.id, reading, after: before)
        tellRead(asked, reading)
        return true
    }

    /// Says why the core turned a step down that only the person can do now.
    private func explain(_ result: JSONValue) {
        if result["reason"]?.string == "already_denied" {
            return note("Not asked again, because you said no to it. If you do want it, ask again")
        }
        guard result["status"]?.string == "refused", let id = result["id"]?.string else { return }
        let why: String? =
            switch result["reason"]?.string {
            case "bad_element" where id == leftToPerson: "This control changes all the time"
            case "element_unknown": "Maximus could not tell which control this is for"
            default: nil
            }
        if let why { problem = "\(why), so it cannot ask you for a yes. This step is left to you." }
    }

    /// While a question waits, the control is read again every second. If the person edits the message, the core sees it
    /// and replaces the card, so the card always shows what a yes would do now.
    private func watchQuestion() {
        watching += 1
        let turn = watching
        clock.at(clock.nowMs + 1000) { [weak self] in
            guard let self, watching == turn, approval != nil, let asked else { return }
            targets.read(asked) { [weak self] reading in
                guard let self, watching == turn, approval != nil else { return }
                let isSame = steadied(reading, for: asked.id).shown == readings[asked.id]?.shown
                changesInARow = isSame ? 0 : changesInARow + 1
                // A clock changes the card every second, so it could never be read and answered. And if an app builds its
                // controls anew all the time, nobody can tell which one the yes was for.
                if changesInARow >= Self.mostChanges {
                    changesInARow = 0
                    giveUp(asked.id, reading, after: readings[asked.id])
                    tellRead(asked, reading)
                } else if !isSame {
                    tellRead(asked, reading)
                }
                if watching == turn { watchQuestion() }
            }
        }
    }

    private func perform(_ id: String, _ action: Action) {
        if id == agreedAloud { agreedAloud = nil }
        let reading = readings.removeValue(forKey: id)
        if action.point != nil { cursor?.clicks += 1 }
        lists?.hold(true)
        // They began to write after the look at the control.
        if action.kind == .type || action.kind == .key, pause.isWriting { return ended(id, .failed("the person is writing to Maximus"), at: nil) }
        // Reported even after everything was let go: the core has to know whether some of it had happened.
        input.perform(action, expecting: reading, reply: StepReply(observing: { [weak self] in self?.ended(id, $0, at: $1, facts: $2) }))
    }

    private func ended(_ id: String, _ outcome: Outcome, at ms: UInt64?, facts: JSONValue? = nil) {
        lists?.hold(false)
        let ended = min(ms ?? clock.nowMs, clock.nowMs)
        stepEndedAt = max(stepEndedAt ?? 0, ended)
        link.fresh(from: ended)
        lookAtAim()
        tell(.performed(id: id, outcome, frame: pictures.newest(by: ended), facts: facts))
    }

    /// The place of the last step stays first in the pictures for a while longer, and is shown sharply once.
    private func lookAtAim() {
        guard let aim, clock.nowMs < aim.until else { return }
        self.aim = (aim.display, aim.point, aim.parts, clock.nowMs + Self.aimMs)
        clock.at(clock.nowMs + Self.detailSettleMs) { [weak self] in
            self?.showSharply(ScreenPart(around: aim.point, reach: Self.detailReach), on: aim.display, look: nil)
        }
    }

    private func capture(_ next: Sending) {
        sending = next
        link.pace(next.rate)
        pictureNumbers = PictureNumbers(
            sends: next.view != nil, rate: next.view == nil ? nil : next.rate, arrived: pictureNumbers.arrived, ageMs: pictureNumbers.ageMs)
        lists?.turn(on: next.names)
        let on = next.view != nil
        guard on != isCapturing else { return }
        isCapturing = on
        if !on { forgetFailures() }
        turnScreen()
        if !on { link.drop(.requestOver) }
    }

    private func letGo() {
        round += 1
        lists?.hold(false)
        readings = [:]
        input.releaseAll()
    }

    /// The safe state when the core cannot be trusted to give one.
    private func endEverything() {
        letGo()
        noQuestion()
        unfinished = nil
        drawings = []
        cursor = nil
        capture(Sending())
        setMicrophone(on: false)
        show(.failed, "Maximus must be restarted")
    }

    /// Kept on this Mac, in memory. Never holds typed text.
    private func note(_ line: String) {
        log = Array((log + [line]).suffix(200))
    }
}
