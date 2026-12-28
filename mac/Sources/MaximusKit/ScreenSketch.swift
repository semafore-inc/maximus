import CoreGraphics
import Foundation

/// How bright the screen was in each small square of a picture. It is enough to tell whether a spot still looks the same, and
/// too coarse to read. It stays in memory, and only as long as a step may still be based on that picture.
public struct ScreenSketch: Sendable {
    /// The side of a square, in pixels of the picture.
    static let square = 3
    let width: Int
    let height: Int
    private let squares: [UInt8]

    /// Takes about 2 ms for a whole screen, so whoever has the picture first does it, away from the main thread.
    public init?(_ image: CGImage) {
        (width, height) = (image.width / Self.square, image.height / Self.square)
        guard width > 0, height > 0, let made = Self.squares(of: image, width, height) else { return nil }
        squares = made
    }

    /// Drawn in the picture's own colours. To let the system turn them into grey takes four times as long.
    private static func squares(of image: CGImage, _ width: Int, _ height: Int) -> [UInt8]? {
        let own = image.colorSpace.flatMap { $0.model == .rgb && $0.supportsOutput ? $0 : nil }
        let layout = CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        var colours = [UInt32](repeating: 0, count: width * height)
        let isDrawn = colours.withUnsafeMutableBytes { memory -> Bool in
            guard
                let context = CGContext(
                    data: memory.baseAddress, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                    space: own ?? CGColorSpaceCreateDeviceRGB(), bitmapInfo: layout)
            else { return false }
            context.interpolationQuality = .medium
            context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
            return true
        }
        guard isDrawn else { return nil }
        // How bright the eye finds red, green and blue, in parts of 256.
        return colours.map { colour in
            let red: UInt32 = colour >> 16 & 255, green: UInt32 = colour >> 8 & 255, blue: UInt32 = colour & 255
            let sum: UInt32 = 54 * red + 183 * green + 19 * blue
            return UInt8(sum >> 8)
        }
    }

    /// The part around the point that has to look the same, in squares to each side. It lies inside most buttons, so a frame
    /// that shines when the button is chosen does not count.
    static let reach = (across: 8, down: 3)
    /// An empty spot says nothing, as beside the name in a row. Then more to its sides has to look the same.
    static let widest = 64
    /// Brightness that differs by less than this is noise.
    static let noise = 16
    /// A cursor that blinks is one or two squares wide.
    static let cursor = 2
    /// The least that the edges of both have in common. Another colour behind them, as under the pointer, keeps them.
    static let alike = 0.75
    /// So much of an edge counts as nothing.
    static let faint = 35_000.0

    /// Nothing at all has changed.
    func isSame(as other: ScreenSketch) -> Bool {
        guard width == other.width, height == other.height else { return false }
        return squares.withUnsafeBytes { mine in
            other.squares.withUnsafeBytes { theirs in memcmp(mine.baseAddress!, theirs.baseAddress!, mine.count) == 0 }
        }
    }

    /// Whether the spot around this point, from 0 to 1000 each way, looks as it does in the other one.
    func looks(like other: ScreenSketch, around point: ScreenPoint) -> Bool {
        guard width == other.width, height == other.height else { return false }
        let x = min(width - 1, max(0, Int(point.x / 1000 * Double(width))))
        let y = min(height - 1, max(0, Int(point.y / 1000 * Double(height))))
        let rows = max(0, y - Self.reach.down)...min(height - 1, y + Self.reach.down)
        var across = Self.reach.across
        var columns: ClosedRange<Int> { max(0, x - across)...min(width - 1, x + across) }
        while across < Self.widest, isEmpty(columns, rows), other.isEmpty(columns, rows) { across *= 2 }
        let differs = columns.filter { x in rows.contains { abs(at(x, $0) - other.at(x, $0)) > Self.noise } }
        guard let first = differs.first, let last = differs.last, last - first >= Self.cursor else { return true }
        return likeness(to: other, columns, rows) >= Self.alike
    }

    private func isEmpty(_ columns: ClosedRange<Int>, _ rows: ClosedRange<Int>) -> Bool {
        let first = at(columns.lowerBound, rows.lowerBound)
        return rows.allSatisfy { y in columns.allSatisfy { abs(at($0, y) - first) <= Self.noise } }
    }

    func likeness(to other: ScreenSketch, _ columns: ClosedRange<Int>, _ rows: ClosedRange<Int>) -> Double {
        var (mine, theirs, both) = (0, 0, 0)
        func add(_ a: Int, _ b: Int) { (mine, theirs, both) = (mine + a * a, theirs + b * b, both + a * b) }
        for y in rows {
            for x in columns {
                if x < columns.upperBound { add(at(x + 1, y) - at(x, y), other.at(x + 1, y) - other.at(x, y)) }
                if y < rows.upperBound { add(at(x, y + 1) - at(x, y), other.at(x, y + 1) - other.at(x, y)) }
            }
        }
        // Light text on a dark row has the same edges the other way round.
        return (2 * Double(abs(both)) + Self.faint) / (Double(mine + theirs) + Self.faint)
    }

    private func at(_ x: Int, _ y: Int) -> Int { Int(squares[y * width + x]) }
}
