import Foundation

/// How much sound from before the first loud moment goes along, at 16 kHz. Without it, the first word would lose its beginning.
///
/// Speech is noticed only after 60 ms that stand out from the room. With 96 made-up voices, the first sound of a sentence was up to
/// 240 ms before that, and up to 494 ms if the first word was said softly. With real voices this was not measured.
enum SoundBefore {
    /// Sound that leaves this Mac, and all sound after Stop: 200 ms. The README promises that.
    static let sent = 3_200
    /// Sound that a recogniser on this Mac hears, and nobody else: 600 ms.
    static let here = 9_600
}

/// The first words after Talk, while the connection is being made. They only ever leave whole: if there are too many, all of
/// them are given up, because the end of a sentence can mean the opposite of the whole one.
struct EarlyWords {
    /// One and a half seconds. The connection gives up at two seconds of sound that wait.
    static let most = 24_000
    /// Sound that never leaves this Mac waits for no network.
    static let mostHere = Listener.most
    /// How much is kept from before the first word: see `SoundBefore`.
    var before = SoundBefore.sent
    private(set) var samples: [Float] = []
    private(set) var isSpeech = false

    /// Says no if there are too many.
    mutating func keep(_ new: [Float], isSpeech: Bool, most: Int = Self.most) -> Bool {
        samples += new
        self.isSpeech = self.isSpeech || isSpeech
        if !self.isSpeech { samples = samples.suffix(before) }
        return samples.count <= most
    }
}

/// Listens on this Mac only, so that after Stop no sound is sent until the person begins to speak again.
///
/// Someone may press Stop in the middle of a sentence, so speech only counts as new after a full second of quiet.
struct VoiceGate {
    /// 20 ms at 16 kHz.
    static let block = 320
    /// One second. People breathe and think in the middle of a sentence.
    private static let quietBlocks = 50
    /// Ten seconds. Quiet is not counted beyond that.
    private static let longBlocks = 500
    /// 60 ms, so that a click or a knock is not enough.
    private static let loudBlocks = 3
    /// 120 ms. Semafore takes sound of that length for speech.
    private static let sureBlocks = 6
    /// Softer than this is quiet in any room.
    private static let softest: Float = 0.004

    /// What it lets through never leaves this Mac, so more of it may go along from before the first word.
    let staysHere: Bool
    private(set) var isShut = false
    /// It was shut by Stop, and nothing was let through since.
    private var isAfterStop = false
    /// How loud the room is by itself. Followed all the time, so that it is known when Stop comes.
    private var room: Float = 0.003
    private var rest: [Float] = []
    private var recent: [[Float]] = []
    private var quiet = 0
    private var loud = 0
    /// How many blocks in a row stand out, and how many came since enough did. Followed all the time, too.
    private var run = 0
    private var sinceSpeech: Int?

    /// Someone spoke less than a second ago, so what comes next may be the rest of it.
    var isMidSentence: Bool { sinceSpeech.map { $0 < Self.quietBlocks } ?? false }

    /// Half a second of quiet is enough for the end of a yes or no.
    var isSpeaking: Bool { sinceSpeech.map { $0 < Self.quietBlocks / 2 } ?? false }

    /// For how long nobody has spoken, in ms. An unfinished sentence waits longer for its end than a whole one: see `Endpoint`.
    var quietMs: UInt64 { UInt64(sinceSpeech ?? Self.longBlocks) * 20 }

    /// The same, and it has lasted too long for a knock.
    private(set) var isSurelySpeaking = false

    /// Nothing was heard for so long that whatever was being said is over.
    mutating func forgetSentence() { (run, sinceSpeech, isSurelySpeaking) = (0, nil, false) }

    init(staysHere: Bool = false) { self.staysHere = staysHere }

    mutating func shut(byStop: Bool = false) {
        (isShut, isAfterStop) = (true, isAfterStop || byStop)
        forget()
    }

    /// Something new begins, whatever was heard before.
    mutating func open() {
        (isShut, isAfterStop) = (false, false)
        forget()
        forgetSentence()
    }

    /// Nothing from before now goes along with what is said next.
    mutating func forgetSound() { recent = [] }

    private mutating func forget() {
        (recent, quiet, loud) = ([], 0, 0)
    }

    /// Gives what may be sent: everything while it is open, and nothing while it is shut.
    mutating func pass(_ samples: [Float]) -> [Float] {
        let wasOpen = !isShut
        let all = rest + samples
        let whole = all.count / Self.block * Self.block
        var out: [Float] = []
        for start in stride(from: 0, to: whole, by: Self.block) {
            let part = Array(all[start..<start + Self.block])
            let isLoud = hear(part)
            out += isShut ? wait(part, isLoud) : part
        }
        rest = Array(all[whole...])
        if wasOpen { return samples }
        return isShut ? [] : out + rest
    }

    /// Whether this stands out from the room.
    private mutating func hear(_ part: [Float]) -> Bool {
        let level = (part.reduce(0) { $0 + $1 * $1 } / Float(part.count)).squareRoot()
        defer { room = level < room ? level : room + (level - room) * 0.002 }
        let isLoud = level > max(Self.softest, room * 3)
        run = isLoud ? run + 1 : 0
        sinceSpeech = run >= Self.loudBlocks ? 0 : sinceSpeech.map { min($0 + 1, Self.longBlocks) }
        isSurelySpeaking = run >= Self.sureBlocks || isSurelySpeaking && isSpeaking
        return isLoud
    }

    private mutating func wait(_ part: [Float], _ isLoud: Bool) -> [Float] {
        let before = staysHere && !isAfterStop ? SoundBefore.here : SoundBefore.sent
        recent = Array((recent + [part]).suffix(before / Self.block + Self.loudBlocks))
        loud = isLoud ? loud + 1 : 0
        if !isLoud { quiet += 1 } else if quiet < Self.quietBlocks { quiet = 0 }
        guard quiet >= Self.quietBlocks, loud >= Self.loudBlocks else { return [] }
        let new = recent.flatMap { $0 }
        open()
        // It begins with speech.
        sinceSpeech = 0
        return new
    }
}
