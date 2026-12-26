/// The last pictures of the screen: when each was taken, and what is needed to tell whether a spot has changed since.
struct SeenPictures {
    private enum Trace {
        case kept(ScreenSketch)
        /// It was there, and was thrown away.
        case gone
        /// It could not be made.
        case none
    }
    private struct Picture {
        let number: Int
        let display: Int
        let at: UInt64
        var trace: Trace

        var isKept: Bool { if case .kept = trace { true } else { false } }
    }

    /// The model may take long to answer, and the last step of its answer comes later still.
    static let keptMs: UInt64 = 60_000
    /// Of what was replaced longer ago than this, one a second is enough. With a film on the screen that leaves about 70.
    static let closeMs: UInt64 = 1_000
    private var pictures: [Picture] = []

    /// How many take up memory.
    var sketches: Int { pictures.count(where: \.isKept) }

    func adding(_ frame: CapturedFrame, at ms: UInt64) -> SeenPictures {
        let trace = (frame.sketch ?? ScreenSketch(frame.image)).map(Trace.kept) ?? .none
        let all = pictures + [Picture(number: frame.number, display: frame.display, at: ms, trace: trace)]
        var next = self
        var seconds: [Int: UInt64] = [:]
        next.pictures = all.indices.compactMap { index in
            var picture = all[index]
            // A picture shows the screen until the next one comes, however long that takes.
            let replaced = index + 1 < all.count ? all[index + 1].at : ms
            let age = ms - min(ms, replaced)
            guard age <= Self.keptMs else { return nil }
            guard picture.isKept else { return picture }
            let second = picture.at / 1000
            if age > Self.closeMs, seconds[picture.display] == second { picture.trace = .gone } else { seconds[picture.display] = second }
            return picture
        }
        return next
    }

    /// Nothing of the screen stays in memory while Maximus does not look.
    var withoutSketches: SeenPictures {
        var next = self
        next.pictures = pictures.map { picture in
            var picture = picture
            if picture.isKept { picture.trace = .gone }
            return picture
        }
        return next
    }

    /// The last one that was taken by then.
    func newest(by ms: UInt64) -> Int? { pictures.last { $0.at <= ms }?.number }

    /// Whether one of these spots looks different now from how it looked in that picture. If the picture is forgotten, nobody
    /// can say that it looks the same, so the model has to look again. Nothing if the app never had such a picture.
    func hasMoved(since number: Int?, display: Int, _ points: [ScreenPoint]) -> Bool? {
        guard
            !points.isEmpty, let number, let first = pictures.first, let now = pictures.last(where: { $0.display == display })
        else { return nil }
        if number < first.number { return true }
        guard let index = pictures.lastIndex(where: { $0.number == number && $0.display == display }) else { return nil }
        switch (then(index), now.trace) {
        case (.none, _), (_, .none): return nil
        case (.gone, _), (_, .gone): return true
        case (.kept(let then), .kept(let now)): return points.contains { !now.looks(like: then, around: $0) }
        }
    }

    /// The one before it stands for a picture that was thinned out. What changed between the two then counts as well.
    private func then(_ index: Int) -> Trace {
        guard case .gone = pictures[index].trace else { return pictures[index].trace }
        let display = pictures[index].display
        return pictures[..<index].last { $0.display == display && $0.isKept }?.trace ?? .gone
    }
}
