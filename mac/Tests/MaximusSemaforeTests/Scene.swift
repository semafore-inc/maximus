import CoreGraphics
import Foundation
import MaximusKit

/// A made-up screen of 1470 × 956 with something like text on it, which changes as a real one does.
struct Scene {
    enum Kind: String, CaseIterable, Sendable {
        case typing, scrolling, windowSwitch = "window switch", video
    }

    static let width = 1470, height = 956
    private let context: CGContext
    private var state: UInt32 = 1
    private var step = 0

    init() {
        context = CGContext(
            data: nil, width: Self.width, height: Self.height, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        fill(0, 0, Self.width, Self.height, 0.97)
        for line in 0..<60 { write(line, at: 20, words: 40) }
    }

    var image: CGImage { context.makeImage()! }

    private mutating func roll(_ most: Int) -> Int {
        state = state &* 1_664_525 &+ 1_013_904_223
        return Int(state >> 8) % most
    }

    /// Counts from the top left corner.
    mutating func fill(_ x: Int, _ y: Int, _ width: Int, _ height: Int, _ gray: Double) {
        context.setFillColor(CGColor(srgbRed: gray, green: gray, blue: gray, alpha: 1))
        context.fill(CGRect(x: x, y: Self.height - y - height, width: width, height: height))
    }

    private mutating func write(_ line: Int, at x: Int, words: Int) {
        for word in 0..<words { fill(x + word * 35, 10 + line * 15, 6 + roll(24), 8, Double(roll(50)) / 100) }
    }

    mutating func change(_ kind: Kind) {
        step += 1
        switch kind {
        case .typing: fill(20 + step % 40 * 35, 10 + step / 40 % 60 * 15, 6 + roll(24), 8, Double(roll(50)) / 100)
        case .scrolling:
            // A page of 1000 × 800 beside a list that stays.
            let page = CGRect(x: 400, y: Self.height - 860, width: 1000, height: 800)
            let shown = context.makeImage()!.cropping(to: CGRect(x: 400, y: 60, width: 1000, height: 800))!
            context.saveGState()
            context.clip(to: page)
            context.draw(shown, in: page.offsetBy(dx: 0, dy: 45))
            context.restoreGState()
            fill(400, 815, 1000, 45, 0.97)
            for line in 54..<57 { write(line, at: 405, words: 28) }
        case .windowSwitch:
            // Another window of 1100 × 760 comes to the front.
            fill(200, 80, 1100, 760, step.isMultiple(of: 2) ? 0.9 : 0.2)
            for line in 6..<54 { write(line, at: 215, words: 30) }
        case .video:
            for row in 0..<18 { for column in 0..<32 { fill(500 + column * 20, 300 + row * 20, 20, 20, Double(roll(100)) / 100) } }
        }
    }

    /// The mean difference in the square of 32 pixels that differs most, from 0 to 255. So one word is enough to notice.
    /// Takes a second or so, and never on the main thread: other tests run at the same time, and would lose their steps.
    nonisolated static func distance(_ one: CGImage, _ other: CGImage) async -> Double {
        let (a, b) = (colors(one), colors(other))
        guard a.count == b.count else { return 255 }
        let side = 32
        var most = 0
        for top in stride(from: 0, to: one.height - side + 1, by: side) {
            for left in stride(from: 0, to: one.width - side + 1, by: side) {
                var sum = 0
                for y in top..<(top + side) {
                    let start = (y * one.width + left) * 4
                    for index in start..<(start + side * 4) { sum += abs(Int(a[index]) - Int(b[index])) }
                }
                most = max(most, sum)
            }
        }
        // Every fourth byte is no color, and is the same in both.
        return Double(most) / Double(side * side * 3)
    }

    private static func colors(_ image: CGImage) -> [UInt8] {
        var bytes = [UInt8](repeating: 0, count: image.width * image.height * 4)
        let context = CGContext(
            data: &bytes, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        return bytes
    }
}
