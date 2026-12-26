import Foundation

/// A control as a picture shows it.
public struct ListedControl: Sendable, Equatable {
    /// Empty if it has none, or if its name cannot be told from what it holds.
    public let label: String
    public let role: String
    /// The middle of the part that shows.
    public let point: ScreenPoint
    public init(label: String, role: String, point: ScreenPoint) { (self.label, self.role, self.point) = (label, role, point) }

    /// Nothing that could be a password field is ever listed, so every one of these is open.
    var json: JSONValue {
        ["label": .string(label), "role": .string(role), "x": .number(point.x), "y": .number(point.y), "secure": false]
    }
}

/// Every control that a display showed from `began` to `ended`, on the device's clock.
public struct ControlList: Sendable, Equatable {
    public let controls: [ListedControl]
    public let began: UInt64, ended: UInt64
    public init(_ controls: [ListedControl], began: UInt64, ended: UInt64) {
        (self.controls, self.began, self.ended) = (controls, began, ended)
    }
}

/// A list with a gap does harm, so there is a whole one or none.
public enum ControlReadingEnd: Sendable, Equatable {
    case whole(ControlList)
    case none(Gap)

    public enum Gap: String, Sendable, CaseIterable, Error {
        case notAllowed, slow, many, password, hidden, silent, undescribed, moved, stopped
    }
}

@MainActor public protocol ControlListing: AnyObject {
    /// Lists every control that the display shows, or says why it cannot. It answers later, and never keeps the main thread
    /// waiting. One at a time.
    func list(display: Int, reply: @escaping @MainActor (ControlReadingEnd) -> Void)
    /// Something more important needs the other apps now. The list under way ends early, as `stopped`.
    func stop()
}

/// Decides when the controls are read, and which picture a list belongs to: the screen must have looked the same from the
/// picture to the end of the reading. It keeps the last list in memory only.
@MainActor final class ListKeeper {
    /// At most two lists a second.
    static let paceMs: UInt64 = 500
    /// The system gives a picture at most every 100 ms, and it takes a moment to get here. If none came for so long, nothing
    /// has changed.
    static let quietMs: UInt64 = 250
    /// An app knows of a change a little before the screen shows it.
    static let marginMs: UInt64 = 100

    private struct Picture {
        let number: Int, display: Int, at: UInt64
        /// The system said when it was taken.
        let isExact: Bool
    }

    private let lister: any ControlListing
    private let clock: any SessionClock
    private let onList: @MainActor (_ frame: Int, [ListedControl]) -> Void
    private var isOn = false
    private var isHeld = false
    /// How many steps there were, so that a reading knows if one came into it.
    private var steps = 0
    /// Six seconds of them.
    private static let mostPictures = 64
    private var pictures: [Picture] = []
    private var last: ControlList?
    /// The newest picture that a list was read for, whatever came of it.
    private var tried = 0
    private var began: UInt64?
    private var isReading = false
    private var isWaiting = false
    /// Goes up whenever nothing from before may count.
    private var turn = 0

    init(
        _ lister: any ControlListing, clock: any SessionClock, onList: @escaping @MainActor (_ frame: Int, [ListedControl]) -> Void
    ) {
        (self.lister, self.clock, self.onList) = (lister, clock, onList)
    }

    func turn(on: Bool) {
        guard on != isOn else { return }
        isOn = on
        forget()
    }

    /// The pictures ended, or something in them must not be seen any more.
    func forget() {
        turn += 1
        (pictures, last, tried) = ([], nil, 0)
        if isReading { lister.stop() }
    }

    /// While a step reads its control or happens, no app is asked anything else.
    func hold(_ on: Bool) {
        guard on != isHeld else { return }
        isHeld = on
        guard on else { return look() }
        steps += 1
        // The step may move everything, so a list from before it says nothing about a picture from after it.
        last = nil
        if isReading { lister.stop() }
    }

    func received(_ number: Int, display: Int, takenAt: UInt64?) {
        guard isOn else { return }
        let now = clock.nowMs
        if pictures.last?.display != display { (pictures, last) = ([], nil) }
        pictures = (pictures + [Picture(number: number, display: display, at: min(takenAt ?? now, now), isExact: takenAt != nil)])
            .suffix(Self.mostPictures)
        look()
    }

    private func look() {
        guard isOn, !isHeld, !isReading, !isWaiting, let newest = pictures.last, newest.number > tried else { return }
        let now = clock.nowMs
        if let next = began.map({ $0 + Self.paceMs }), next > now {
            isWaiting = true
            return clock.at(next) { [weak self] in
                self?.isWaiting = false
                self?.look()
            }
        }
        began = now
        isReading = true
        tried = newest.number
        let (mine, before) = (turn, steps)
        lister.list(display: newest.display) { [weak self] end in
            guard let self else { return }
            isReading = false
            // It may have been over just before it could be stopped.
            if turn == mine { ended(steps == before ? end : .none(.stopped)) }
            look()
        }
    }

    private func ended(_ end: ControlReadingEnd) {
        guard case .whole(let list) = end else {
            last = nil
            // It was only in the way. The picture can still have its list.
            if end == .none(.stopped) { tried = 0 }
            return
        }
        let before = last
        last = list
        // The same before and after a picture, so also while it was taken.
        if let before, before.controls == list.controls,
            let between = pictures.last(where: { $0.isExact && $0.at >= before.ended + Self.marginMs && $0.at <= list.began })
        {
            return give(list, to: between)
        }
        guard let picture = pictures.last, picture.at <= list.began else { return }
        let mine = turn
        clock.at(list.ended + Self.quietMs) { [weak self] in
            guard let self, turn == mine, pictures.last?.number == picture.number else { return }
            give(list, to: picture)
        }
    }

    private func give(_ list: ControlList, to picture: Picture) {
        pictures.removeAll { $0.number < picture.number }
        onList(picture.number, list.controls)
    }
}
