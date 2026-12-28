import Foundation

/// Where in the sound of one sentence somebody speaks, by the place of each sample. A word began where the sound did.
struct Loudness {
    /// 20 ms at 16 kHz.
    static let block = 320
    /// 160 ms. Shorter quiet is the middle of a word, as before a "t".
    private static let gap = 8
    /// Softer than this is quiet in any room. The same as in `VoiceGate`.
    private static let softest: Float = 0.004

    private var loud: [Bool] = []
    private var rest: [Float] = []
    private var room: Float = 0.003

    var isKnown: Bool { !loud.isEmpty }

    mutating func hear(_ samples: [Float]) {
        let all = rest + samples
        let whole = all.count / Self.block * Self.block
        for start in stride(from: 0, to: whole, by: Self.block) {
            let level = (all[start..<start + Self.block].reduce(0) { $0 + $1 * $1 } / Float(Self.block)).squareRoot()
            loud.append(level > max(Self.softest, room * 3))
            room = level < room ? level : room + (level - room) * 0.002
        }
        rest = Array(all[whole...])
    }

    /// Whether somebody speaks at this second of the sound.
    func isLoud(at second: Double) -> Bool {
        let at = Self.index(second)
        return loud.indices.contains(at) && loud[at]
    }

    /// The last second from `after` up to `upTo` at which somebody began to speak after a gap.
    func onset(after: Double, upTo: Double) -> Double? {
        let (low, high) = (max(0, Self.index(after)), min(Self.index(upTo), loud.count - 1))
        guard low <= high else { return nil }
        let found = (low...high).reversed().first { at in
            loud[at] && (at + 1 >= loud.count || loud[at + 1]) && !loud[max(0, at - Self.gap)..<at].contains(true)
        }
        return found.map { Double($0 * Self.block) / 16_000 }
    }

    private static func index(_ second: Double) -> Int { Int((max(0, min(second, 86_400)) * 16_000 / Double(block)).rounded(.down)) }
}
