import CoreGraphics

/// How much of a window its app says nothing about. An empty margin looks the same from here as something that the app draws
/// itself or has not loaded yet, so a large part means that nobody knows what is there.
struct Blankness {
    /// Smaller than this it is the space between things: 200 by 200 points.
    static let least: CGFloat = 40_000
    /// The largest share of what shows of a window that may be left over in one piece.
    static let most: CGFloat = 0.25
    /// The same for what lies in nothing but the window itself: a side or a bar that the app draws without a word. An empty
    /// margin mostly lies in a page or a group.
    static let mostBare: CGFloat = 0.05
    /// Things stand this far apart without anything between them.
    static let space: CGFloat = 10
    /// The parts are laid on a grid of squares this wide.
    static let step: CGFloat = 10
    /// No display is as wide as this.
    private static let widest: CGFloat = 100_000

    let shown: CGFloat
    /// The largest upright rectangle without anything in it.
    let gap: CGFloat

    func isTooLarge(most: CGFloat = most) -> Bool { gap >= Self.least && gap > shown * most }

    init(of pieces: [CGRect], told: [CGRect]) {
        shown = pieces.reduce(0) { $0 + $1.area }
        let whole = pieces.reduce(CGRect.null) { $0.union($1) }
        // The numbers come from other apps, and one that is no number would end Maximus below.
        guard shown >= Self.least, (0...Self.widest).contains(whole.width), (0...Self.widest).contains(whole.height) else {
            gap = 0
            return
        }
        let columns = Int(whole.width / Self.step), rows = Int(whole.height / Self.step)
        var isOpen = [Bool](repeating: false, count: columns * rows)
        func mark(_ rect: CGRect, _ value: Bool) {
            guard rect.isNull || rect.isNumber else { return }
            let part = rect.intersection(whole)
            guard !part.isNull, !part.isEmpty else { return }
            // The squares whose middle is in it.
            let x = Self.squares(part.minX - whole.minX, part.maxX - whole.minX, of: columns)
            let y = Self.squares(part.minY - whole.minY, part.maxY - whole.minY, of: rows)
            for row in y { for column in x { isOpen[row * columns + column] = value } }
        }
        pieces.forEach { mark($0, true) }
        told.forEach { mark($0.insetBy(dx: -Self.space, dy: -Self.space), false) }
        gap = CGFloat(Self.largest(isOpen, columns: columns)) * Self.step * Self.step
    }

    private static func squares(_ from: CGFloat, _ to: CGFloat, of count: Int) -> Range<Int> {
        let first = max(0, Int((from / step - 0.5).rounded(.up))), last = min(count, Int((to / step - 0.5).rounded(.up)))
        return first..<max(first, last)
    }

    /// The most squares in one rectangle. Row by row, each column counts how many open squares lie above it.
    private static func largest(_ isOpen: [Bool], columns: Int) -> Int {
        guard columns > 0 else { return 0 }
        var heights = [Int](repeating: 0, count: columns)
        var best = 0
        for start in stride(from: 0, to: isOpen.count, by: columns) {
            for column in 0..<columns { heights[column] = isOpen[start + column] ? heights[column] + 1 : 0 }
            // Columns that rise. One that is lower ends the rectangles of the higher ones before it.
            var rising: [(from: Int, height: Int)] = []
            for column in 0...columns {
                let height = column < columns ? heights[column] : 0
                var from = column
                while let last = rising.last, last.height >= height {
                    best = max(best, last.height * (column - last.from))
                    from = last.from
                    rising.removeLast()
                }
                rising.append((from, height))
            }
        }
        return best
    }
}
