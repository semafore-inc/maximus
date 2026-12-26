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
    public init(_ text: String, words: [Word] = [], isCut: Bool = false) { (self.text, self.words, self.isCut) = (text, words, isCut) }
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
    func stop()
}
