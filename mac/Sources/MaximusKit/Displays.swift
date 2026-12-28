import CoreGraphics
import Foundation

/// A part of one display, in thousandths of its width and height from its top left corner.
public struct ScreenPart: Sendable, Hashable {
    public var x: Double, y: Double, width: Double, height: Double
    public init(x: Double, y: Double, width: Double, height: Double) {
        (self.x, self.y, self.width, self.height) = (x, y, width, height)
    }

    public static let whole = ScreenPart(x: 0, y: 0, width: 1000, height: 1000)

    /// A square part around a point, cut off at the edges of the display.
    public init(around point: ScreenPoint, reach: Double) {
        let (left, top) = (max(0, point.x - reach), max(0, point.y - reach))
        self.init(x: left, y: top, width: min(1000, point.x + reach) - left, height: min(1000, point.y + reach) - top)
    }

    /// What lies on the display. Nothing if none of it does, or if it is no part at all.
    public var onDisplay: ScreenPart? {
        guard [x, y, width, height].allSatisfy(\.isFinite) else { return nil }
        let (left, top) = (max(0, x), max(0, y))
        let (right, bottom) = (min(1000, x + width), min(1000, y + height))
        return right > left && bottom > top ? ScreenPart(x: left, y: top, width: right - left, height: bottom - top) : nil
    }

    /// The same part in the pixels of a picture of the whole display, or in its points.
    public func rect(in size: CGSize) -> CGRect {
        CGRect(x: x / 1000 * size.width, y: y / 1000 * size.height, width: width / 1000 * size.width, height: height / 1000 * size.height)
    }
}

/// The displays of the computer, as the contract numbers them: the main one is 1, and the others follow from left to
/// right and from top to bottom. The numbers count until a display comes or goes.
public struct DisplayList: Sendable, Equatable {
    public struct One: Sendable, Equatable {
        /// What the system calls it.
        public let id: UInt32
        /// In points, counted from the top left corner of the main display, as input and Accessibility do.
        public let bounds: CGRect
        public init(id: UInt32, bounds: CGRect) { (self.id, self.bounds) = (id, bounds) }
    }

    /// In the order of their numbers.
    public let all: [One]

    public init(_ found: [One], main: UInt32) {
        all = found.sorted {
            ($0.id == main ? 0 : 1, $0.bounds.minX, $0.bounds.minY, $0.id) < ($1.id == main ? 0 : 1, $1.bounds.minX, $1.bounds.minY, $1.id)
        }
    }

    public var count: Int { all.count }

    private func one(_ number: Int) -> One? { all.indices.contains(number - 1) ? all[number - 1] : nil }
    public func bounds(_ number: Int) -> CGRect? { one(number)?.bounds }
    public func id(_ number: Int) -> UInt32? { one(number)?.id }
    public func number(of id: UInt32) -> Int? { all.firstIndex { $0.id == id }.map { $0 + 1 } }

    public func number(at point: CGPoint) -> Int? { all.firstIndex { $0.bounds.contains(point) }.map { $0 + 1 } }

    /// The display that shows most of a window. Nothing if none shows any of it.
    public func number(holding window: CGRect) -> Int? {
        let shown = all.enumerated().map { (number: $0.offset + 1, area: Self.area($0.element.bounds.intersection(window))) }
        return shown.filter { $0.area > 0 }.max { $0.area < $1.area }?.number
    }

    private static func area(_ rect: CGRect) -> CGFloat { rect.isNull ? 0 : rect.width * rect.height }

    /// What of a rectangle lies on a display, in thousandths of it.
    public func part(_ rect: CGRect, of number: Int) -> ScreenPart? {
        guard let bounds = bounds(number), bounds.width > 0, bounds.height > 0 else { return nil }
        let shown = bounds.intersection(rect)
        guard !shown.isNull, shown.width > 0, shown.height > 0 else { return nil }
        return ScreenPart(
            x: (shown.minX - bounds.minX) / bounds.width * 1000, y: (shown.minY - bounds.minY) / bounds.height * 1000,
            width: shown.width / bounds.width * 1000, height: shown.height / bounds.height * 1000)
    }
}

/// Decides which display the pictures show: the one with the window in front, or the one that the person points at,
/// whichever came last. A step names its own.
public struct DisplayFollow: Sendable {
    /// A pointer that crosses a display on its way elsewhere is there for less than this.
    public static let restMs: UInt64 = 400
    /// How long the display of a step stays, so that the pictures show what the step did.
    public static let stepMs: UInt64 = 3000

    private var front: (display: Int, at: UInt64)?
    /// Where the pointer is, since when, and when it last moved there.
    private var pointer: (display: Int, since: UInt64, moved: UInt64)?
    /// Where it last stayed for a while.
    private var rested: (display: Int, at: UInt64)?
    private var step: (display: Int, at: UInt64)?

    public init() {}

    /// The window in front is on this display. Nothing if nobody knows.
    public mutating func front(on display: Int?, at ms: UInt64) {
        guard let display, display != front?.display else { return }
        front = (display, ms)
    }

    /// The person's pointer is on this display. Nothing if nobody may know.
    public mutating func pointer(on display: Int?, at ms: UInt64) {
        guard let display else { return }
        pointer = (display, pointer?.display == display ? pointer?.since ?? ms : ms, ms)
    }

    /// A step is about to be carried out there.
    public mutating func step(on display: Int, at ms: UInt64) { step = (display, ms) }

    /// - Parameter count: how many displays there are.
    public mutating func choice(at ms: UInt64, count: Int) -> Int {
        let isThere = { (display: Int) in display >= 1 && display <= count }
        if let step, ms < step.at + Self.stepMs, isThere(step.display) { return step.display }
        if let pointer, ms >= pointer.since + Self.restMs { rested = (pointer.display, pointer.moved) }
        let pointed = rested.flatMap { isThere($0.display) ? $0 : nil }
        let inFront = front.flatMap { isThere($0.display) ? $0 : nil }
        switch (pointed, inFront) {
        case (let pointed?, let inFront?): return pointed.at >= inFront.at ? pointed.display : inFront.display
        case (let one?, nil), (nil, let one?): return one.display
        case (nil, nil): return 1
        }
    }
}
