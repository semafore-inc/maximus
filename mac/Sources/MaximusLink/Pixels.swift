import CoreGraphics
import Foundation
import MaximusKit

/// The size of a picture in pixels.
public struct PictureSize: Sendable, Equatable {
    public let width: Int
    public let height: Int
    public init(width: Int, height: Int) {
        self.width = width
        self.height = height
    }
}

/// A rectangle of a picture, in pixels from the top left corner.
struct PixelArea: Sendable, Hashable {
    let x: Int, y: Int, width: Int, height: Int

    var pixels: Int { width * height }
    var rect: CGRect { CGRect(x: x, y: y, width: width, height: height) }

    /// What both cover. Nothing if they do not touch.
    func intersection(_ other: PixelArea) -> PixelArea? {
        let (left, top) = (max(x, other.x), max(y, other.y))
        let (right, bottom) = (min(x + width, other.x + other.width), min(y + height, other.y + other.height))
        return right > left && bottom > top ? PixelArea(x: left, y: top, width: right - left, height: bottom - top) : nil
    }

    func joined(_ other: PixelArea) -> PixelArea {
        let (left, top) = (min(x, other.x), min(y, other.y))
        return PixelArea(
            x: left, y: top, width: max(x + width, other.x + other.width) - left,
            height: max(y + height, other.y + other.height) - top)
    }
}

extension PixelArea {
    /// A part of the display in the pixels of a picture, widened to the squares that changes are found in. Nothing if no
    /// part of it lies in the picture.
    init?(_ part: ScreenPart, in pixels: Pixels) {
        guard let part = part.onDisplay else { return nil }
        let rect = part.rect(in: CGSize(width: pixels.width, height: pixels.height))
        let tile = Double(Pixels.tile)
        let (left, top) = (Int((rect.minX / tile).rounded(.down)) * Pixels.tile, Int((rect.minY / tile).rounded(.down)) * Pixels.tile)
        let right = min(pixels.width, Int((rect.maxX / tile).rounded(.up)) * Pixels.tile)
        let bottom = min(pixels.height, Int((rect.maxY / tile).rounded(.up)) * Pixels.tile)
        guard right > left, bottom > top else { return nil }
        self.init(x: left, y: top, width: right - left, height: bottom - top)
    }
}

/// The pixels of one picture, to find out what changed since. They are only ever in memory.
struct Pixels: Sendable {
    let width: Int, height: Int
    /// 4 bytes a pixel, and nothing between the rows.
    private let bytes: Data
    private var row: Int { width * 4 }

    private init(width: Int, height: Int, bytes: Data) { (self.width, self.height, self.bytes) = (width, height, bytes) }

    /// These pixels, with those of a newer picture in some areas: what a server has that got only these areas.
    func patched(with new: Pixels, in areas: [PixelArea]) -> Pixels? {
        guard width == new.width, height == new.height else { return nil }
        var bytes = bytes
        bytes.withUnsafeMutableBytes { to in
            new.bytes.withUnsafeBytes { from in
                guard let to = to.baseAddress, let from = from.baseAddress else { return }
                for area in areas.compactMap({ $0.intersection(PixelArea(x: 0, y: 0, width: width, height: height)) }) {
                    for y in area.y..<area.y + area.height {
                        let start = y * row + area.x * 4
                        memcpy(to + start, from + start, area.width * 4)
                    }
                }
            }
        }
        return Pixels(width: width, height: height, bytes: bytes)
    }

    /// - Parameter limit: a larger picture is made smaller, and keeps its shape.
    init?(_ image: CGImage, within limit: PictureSize?) {
        let size = Self.size(of: image, within: limit)
        (width, height) = (size.width, size.height)
        var bytes = Data(count: width * height * 4)
        let isDrawn = bytes.withUnsafeMutableBytes { memory -> Bool in
            guard let context = Self.context(memory.baseAddress, size) else { return false }
            // Nothing of what was there before shines through.
            context.setBlendMode(.copy)
            context.interpolationQuality = .high
            context.draw(image, in: CGRect(x: 0, y: 0, width: size.width, height: size.height))
            return true
        }
        guard isDrawn else { return nil }
        self.bytes = bytes
    }

    static func size(of image: CGImage, within limit: PictureSize?) -> PictureSize {
        guard let limit else { return PictureSize(width: image.width, height: image.height) }
        let scale = min(1, Double(limit.width) / Double(image.width), Double(limit.height) / Double(image.height))
        return PictureSize(
            width: max(1, Int((Double(image.width) * scale).rounded())),
            height: max(1, Int((Double(image.height) * scale).rounded())))
    }

    private static let layout = CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
    private static let colors = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()

    private static func context(_ memory: UnsafeMutableRawPointer?, _ size: PictureSize) -> CGContext? {
        CGContext(
            data: memory, width: size.width, height: size.height, bitsPerComponent: 8, bytesPerRow: size.width * 4,
            space: colors, bitmapInfo: layout)
    }

    /// Shares its memory with this.
    var image: CGImage? {
        CGDataProvider(data: bytes as CFData).flatMap {
            CGImage(
                width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: row, space: Self.colors,
                bitmapInfo: CGBitmapInfo(rawValue: Self.layout), provider: $0, decode: nil, shouldInterpolate: false,
                intent: .defaultIntent)
        }
    }

    // MARK: What changed

    /// JPEG works in squares of 16, so an area that begins and ends with one stays clean at its edges.
    static let tile = 32
    /// More areas than that become one.
    static let mostAreas = 32
    /// Every area costs its own header, and a call to the encoder. So two become one if that adds no more pixels.
    static let worthJoining = 4 * tile * tile
    /// If more of the picture changed than that, a full one is hardly larger, and it starts afresh.
    static let mostChanged = 0.6

    /// Everything that is not exactly as it was lies in one of these areas. Empty if nothing changed.
    ///
    /// Every pixel is compared. That takes less than a hundredth of the time that a full picture takes to encode, so what the
    /// system reports as changed would save nothing, and a report that leaves something out would do harm.
    ///
    /// - Returns: nothing if only a full picture makes sense.
    func changes(since old: Pixels) -> [PixelArea]? {
        guard var areas = allChanges(since: old) else { return nil }
        if areas.count > Self.mostAreas { areas = [areas.dropFirst().reduce(areas[0]) { $0.joined($1) }] }
        let changed = areas.reduce(0) { $0 + $1.pixels }
        return Double(changed) > Self.mostChanged * Double(width * height) ? nil : areas
    }

    /// The same, however many they are and however much changed. Nothing only if the pictures cannot be compared.
    func allChanges(since old: Pixels) -> [PixelArea]? {
        guard width == old.width, height == old.height else { return nil }
        return Self.joined(changedRuns(since: old))
    }

    /// One area for each row of changed tiles that lie next to each other.
    private func changedRuns(since old: Pixels) -> [PixelArea] {
        bytes.withUnsafeBytes { new in
            old.bytes.withUnsafeBytes { old in
                guard let new = new.baseAddress, let old = old.baseAddress else { return [] }
                return stride(from: 0, to: height, by: Self.tile).flatMap { top in
                    let rows = top..<min(height, top + Self.tile)
                    return runs(in: rows) { x, count in
                        rows.contains { y in
                            let start = y * row + x * 4
                            return memcmp(new + start, old + start, count * 4) != 0
                        }
                    }
                }
            }
        }
    }

    private func runs(in rows: Range<Int>, isChanged: (_ x: Int, _ count: Int) -> Bool) -> [PixelArea] {
        guard isChanged(0, width) else { return [] }
        var found: [PixelArea] = []
        for x in stride(from: 0, to: width, by: Self.tile) {
            let count = min(Self.tile, width - x)
            guard isChanged(x, count) else { continue }
            let tile = PixelArea(x: x, y: rows.lowerBound, width: count, height: rows.count)
            if let last = found.last, last.x + last.width == x {
                found[found.count - 1] = last.joined(tile)
            } else {
                found.append(tile)
            }
        }
        return found
    }

    /// Fewer areas, which cover at least the same.
    static func joined(_ areas: [PixelArea]) -> [PixelArea] {
        var done: [PixelArea] = []
        for area in areas {
            var area = area
            while let near = done.firstIndex(where: { $0.joined(area).pixels <= $0.pixels + area.pixels + worthJoining }) {
                area = area.joined(done.remove(at: near))
            }
            done.append(area)
        }
        return done
    }
}
