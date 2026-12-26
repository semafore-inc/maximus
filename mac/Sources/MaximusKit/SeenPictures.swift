/// The last pictures of the screen: when each was taken, and what is needed to tell whether a spot has changed since.
struct SeenPictures {
    private struct Picture {
        let number: Int
        let display: Int
        let at: UInt64
        var sketch: ScreenSketch?
    }

    /// Six seconds of them. No step takes so long to say that it ended.
    static let most = 64
    private var pictures: [Picture] = []

    func adding(_ frame: CapturedFrame, at ms: UInt64) -> SeenPictures {
        var next = self
        let picture = Picture(number: frame.number, display: frame.display, at: ms, sketch: ScreenSketch(frame.image))
        next.pictures = (pictures + [picture]).suffix(Self.most)
        return next
    }

    /// Nothing of the screen stays in memory while Maximus does not look.
    var withoutSketches: SeenPictures {
        var next = self
        next.pictures = pictures.map { Picture(number: $0.number, display: $0.display, at: $0.at) }
        return next
    }

    /// The last one that was taken by then.
    func newest(by ms: UInt64) -> Int? { pictures.last { $0.at <= ms }?.number }

    /// Whether one of these spots looks different now from how it looked in that picture. Nothing if that is not known.
    func hasMoved(since number: Int?, display: Int, _ points: [ScreenPoint]) -> Bool? {
        guard
            !points.isEmpty, let number, let then = pictures.last(where: { $0.number == number && $0.display == display })?.sketch,
            let now = pictures.last(where: { $0.display == display })?.sketch
        else { return nil }
        return points.contains { !now.looks(like: then, around: $0) }
    }
}
