/// Somebody spoke, and the recogniser gave no word of it. That happens to one short word more than to anything else, and then nothing would
/// show that it did not count. This says when the bar tells the person: once for each question and once for each time that Maximus works, so that a
/// television in the room does not bring the line back again and again.
struct Unheard {
    static let words = "I didn't catch that. Say it again, or press a button."
    /// While Maximus works, nobody has to answer, so the line goes again.
    static let showsForMs: UInt64 = 10_000
    /// The least time between two lines while Maximus works, also if a voice in the room began a new request in between.
    static let apartMs: UInt64 = 60_000

    private var card: String?
    private var isWorkTold = false
    private var lastAt: UInt64?

    /// Whether to say it now. If so, it counts as said.
    /// - Parameter card: the step that a question is about. Nothing while Maximus works.
    mutating func isNews(card: String?, nowMs: UInt64) -> Bool {
        if let card {
            guard card != self.card else { return false }
            self.card = card
        } else {
            guard !isWorkTold, lastAt.map({ nowMs >= $0 + Self.apartMs }) ?? true else { return false }
            isWorkTold = true
        }
        lastAt = nowMs
        return true
    }

    /// Nothing is under way any more. What comes next is another request.
    mutating func workIsOver() { isWorkTold = false }
}
