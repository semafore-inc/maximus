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
        /// When the screen began to look exactly like this. Until something changes, all pictures have the same.
        let since: UInt64
        /// The number of the first picture that looked like this.
        let first: Int
        var trace: Trace

        var isKept: Bool { if case .kept = trace { true } else { false } }
    }

    /// The model may take long to answer, and the last step of its answer comes later still.
    static let keptMs: UInt64 = 60_000
    /// Nothing is thrown away that was replaced less than this ago.
    static let closeMs: UInt64 = 1_000
    /// What the screen showed for this long is always kept. Of the rest, one a second is enough: with a film on the screen that
    /// leaves about 70, and 130 at the very most.
    static let quickMs: UInt64 = 500
    private var pictures: [Picture] = []

    /// How many take up memory.
    var sketches: Int { Set(pictures.filter(\.isKept).map(\.first)).count }

    func adding(_ frame: CapturedFrame, at ms: UInt64) -> SeenPictures {
        var next = self
        next.pictures = Self.thinned(pictures + [following(frame, at: ms)], at: ms)
        return next
    }

    /// If nothing has changed, it shares the memory of the one before it.
    private func following(_ frame: CapturedFrame, at ms: UInt64) -> Picture {
        let sketch = frame.sketch ?? ScreenSketch(frame.image)
        if let last = pictures.last, last.display == frame.display, case .kept(let before) = last.trace, sketch?.isSame(as: before) == true {
            return Picture(number: frame.number, display: frame.display, at: ms, since: last.since, first: last.first, trace: last.trace)
        }
        return Picture(
            number: frame.number, display: frame.display, at: ms, since: ms, first: frame.number, trace: sketch.map(Trace.kept) ?? .none)
    }

    private static func thinned(_ all: [Picture], at ms: UInt64) -> [Picture] {
        // When the screen stopped looking like each of them.
        var ends = [UInt64](repeating: ms, count: all.count)
        for index in all.indices.dropLast().reversed() {
            ends[index] = all[index + 1].first == all[index].first ? ends[index + 1] : all[index + 1].at
        }
        var seconds: [Int: (second: UInt64, first: Int)] = [:]
        return all.indices.compactMap { index in
            var picture = all[index]
            // A picture shows the screen until the next one comes, however long that takes.
            let replaced = index + 1 < all.count ? all[index + 1].at : ms
            guard ms - min(ms, replaced) <= keptMs else { return nil }
            guard picture.isKept else { return picture }
            let (end, second) = (ends[index], picture.since / 1000)
            let isQuick = end - min(end, picture.since) < quickMs && ms - min(ms, end) > closeMs
            if isQuick, let kept = seconds[picture.display], kept.second == second, kept.first != picture.first {
                picture.trace = .gone
            } else {
                seconds[picture.display] = (second, picture.first)
            }
            return picture
        }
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
        switch (pictures[index].trace, now.trace) {
        case (.none, _), (_, .none): return nil
        case (_, .gone): return true
        case (.kept(let then), .kept(let now)): return differs(then, now, points)
        // The ones before and after it stand for a picture that was thinned out. Something may have come and gone between them.
        case (.gone, .kept(let now)):
            guard let before = kept(in: pictures[..<index].reversed(), display), let after = kept(in: pictures[index...], display) else { return true }
            return differs(before, now, points) || differs(after, now, points)
        }
    }

    private func differs(_ then: ScreenSketch, _ now: ScreenSketch, _ points: [ScreenPoint]) -> Bool {
        points.contains { !now.looks(like: then, around: $0) }
    }

    private func kept(in some: some Sequence<Picture>, _ display: Int) -> ScreenSketch? {
        for picture in some where picture.display == display {
            if case .kept(let sketch) = picture.trace { return sketch }
        }
        return nil
    }
}
