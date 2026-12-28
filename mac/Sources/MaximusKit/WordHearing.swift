import Foundation

/// What was recognised of one sentence.
public struct HeardWords: Sendable, Equatable {
    public struct Word: Sendable, Equatable {
        public let text: String
        /// Seconds of sound before it.
        public let begin: Double
        public init(_ text: String, begin: Double) { (self.text, self.begin) = (text, begin) }
    }
    public let text: String
    public let words: [Word]
    /// The end is missing, so this can mean the opposite of what was said.
    public let isCut: Bool
    /// All of it was heard, but nobody can tell what it asks for. `isCut` says the same to those who only know that.
    public let isUnclear: Bool
    /// What was heard while the person spoke, if `text` is what was heard the second time. Only a yes that both have is one.
    public let first: String?
    public init(_ text: String, words: [Word] = [], isCut: Bool = false, isUnclear: Bool = false, first: String? = nil) {
        (self.text, self.words, self.isCut, self.isUnclear, self.first) = (text, words, isCut, isUnclear, first)
    }

    /// False for nothing but marks, which a recogniser may write for a noise.
    public var hasWord: Bool { text.contains { $0.isLetter || $0.isNumber } }
}

/// Recognises words on this Mac, in a program that the app itself started and talks to directly. They never come through the server,
/// which could then agree to its own steps.
@MainActor public protocol WordHearing: AnyObject {
    /// All of the sentence so far, each time there is more or something in it changed.
    var onWords: ((HeardWords) -> Void)? { get set }
    /// False if this Mac cannot do it, or not yet.
    var isReady: Bool { get }
    /// A new sentence. Forgets everything before.
    func start()
    /// 16 kHz mono samples, from -1 to 1.
    func hear(_ samples: [Float])
    /// The person stopped speaking. Gives the whole sentence, once nothing in it changes any more.
    func finish(_ reply: @escaping @MainActor (HeardWords) -> Void)
    /// The person speaks again, and that has to wait for the reply. So it should come at once, even if it could still get better.
    func hurry()
    func stop()
}

extension WordHearing {
    public func hurry() {}
}
