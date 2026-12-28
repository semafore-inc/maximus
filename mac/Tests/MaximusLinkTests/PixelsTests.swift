import CoreGraphics
import Foundation
import ImageIO
import MaximusKit
import Testing

@testable import MaximusLink

/// Made-up numbers that are the same every time.
struct Dice {
    private var state: UInt32
    init(_ seed: Int) { state = UInt32(truncatingIfNeeded: seed) &* 2_654_435_761 &+ 1 }
    mutating func roll(_ range: Range<Int>) -> Int {
        state = state &* 1_664_525 &+ 1_013_904_223
        return range.lowerBound + Int(state >> 8) % range.count
    }
}

/// A made-up screen that tests paint on. Rectangles count from the top left corner.
struct Canvas {
    let context: CGContext
    init(_ width: Int, _ height: Int) {
        context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        fill(PixelArea(x: 0, y: 0, width: width, height: height), 0.95)
    }
    func fill(_ area: PixelArea, _ gray: Double) {
        context.setFillColor(CGColor(srgbRed: gray, green: gray, blue: gray, alpha: 1))
        context.fill(CGRect(x: area.x, y: context.height - area.y - area.height, width: area.width, height: area.height))
    }
    /// Something like text.
    func write(lines: Range<Int>, seed: Int) {
        var dice = Dice(seed)
        for line in lines {
            for word in 0..<(context.width / 35) {
                fill(PixelArea(x: 8 + word * 35, y: 10 + line * 15, width: dice.roll(6..<30), height: 8), Double(dice.roll(0..<50)) / 100)
            }
        }
    }
    var image: CGImage { context.makeImage()! }
    var pixels: Pixels { Pixels(image, within: nil)! }
}

struct PixelsTests {
    /// Red, green and blue of every pixel.
    static func colors(_ image: CGImage) -> [UInt8] {
        var bytes = [UInt8](repeating: 0, count: image.width * image.height * 4)
        let context = CGContext(
            data: &bytes, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        return bytes.enumerated().filter { $0.offset % 4 != 3 }.map(\.element)
    }

    /// As the server does it.
    static func laid(_ areas: [(PixelArea, CGImage)], over old: CGImage) -> CGImage {
        let context = CGContext(
            data: nil, width: old.width, height: old.height, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        context.draw(old, in: CGRect(x: 0, y: 0, width: old.width, height: old.height))
        for (area, image) in areas {
            context.draw(image, in: CGRect(x: area.x, y: old.height - area.y - area.height, width: area.width, height: area.height))
        }
        return context.makeImage()!
    }

    @Test func aStillScreenHasNoAreas() throws {
        let canvas = Canvas(333, 201)
        canvas.write(lines: 0..<10, seed: 1)
        #expect(canvas.pixels.changes(since: canvas.pixels) == [])
    }

    /// The one rule that matters: with the areas, the old picture becomes exactly the new one.
    @Test(arguments: 0..<60) func nothingThatChangedIsLeftOut(seed: Int) throws {
        var dice = Dice(seed)
        let canvas = Canvas(dice.roll(1..<700), dice.roll(1..<500))
        canvas.write(lines: 0..<20, seed: seed)
        let (old, oldImage) = (canvas.pixels, canvas.image)
        for _ in 0..<dice.roll(1..<60) {
            let (x, y) = (dice.roll(0..<canvas.context.width), dice.roll(0..<canvas.context.height))
            let width = min(dice.roll(1..<40), canvas.context.width - x), height = min(dice.roll(1..<20), canvas.context.height - y)
            canvas.fill(PixelArea(x: x, y: y, width: width, height: height), Double(dice.roll(0..<100)) / 100)
        }
        let new = canvas.pixels
        guard let areas = new.changes(since: old) else { return }
        #expect(areas.count <= Pixels.mostAreas)
        let bounds = CGRect(x: 0, y: 0, width: new.width, height: new.height)
        #expect(areas.allSatisfy { $0.pixels > 0 && bounds.contains($0.rect) })
        let picture = try #require(new.image)
        let parts = try areas.map { ($0, try #require(picture.cropping(to: $0.rect))) }
        #expect(Self.colors(Self.laid(parts, over: oldImage)) == Self.colors(canvas.image))
    }

    @Test func oneChangedPixelIsFound() {
        for (x, y) in [(0, 0), (639, 479), (0, 479), (639, 0), (320, 31)] {
            let canvas = Canvas(640, 480)
            let old = canvas.pixels
            canvas.fill(PixelArea(x: x, y: y, width: 1, height: 1), 0.949)
            canvas.fill(PixelArea(x: x, y: y, width: 1, height: 1), 0.94)
            let areas = canvas.pixels.changes(since: old)
            #expect(areas == [PixelArea(x: x / 32 * 32, y: y / 32 * 32, width: 32, height: 32)])
        }
    }

    @Test func aTypedWordIsOneSmallArea() throws {
        let canvas = Canvas(1470, 956)
        let old = canvas.pixels
        canvas.fill(PixelArea(x: 300, y: 401, width: 9, height: 12), 0.1)
        canvas.fill(PixelArea(x: 340, y: 401, width: 9, height: 12), 0.1)
        let areas = try #require(canvas.pixels.changes(since: old))
        #expect(areas.count == 1 && areas[0].pixels <= 4 * 32 * 32)
    }

    @Test func farApartIsNotJoined() {
        let areas = [PixelArea(x: 0, y: 0, width: 32, height: 32), PixelArea(x: 1408, y: 896, width: 32, height: 32)]
        #expect(Pixels.joined(areas) == areas)
    }

    @Test func manySpecksBecomeFewAreasOrAFullPicture() {
        let canvas = Canvas(1470, 956)
        let old = canvas.pixels
        for column in 0..<8 { for row in 0..<5 { canvas.fill(PixelArea(x: column * 192, y: row * 192, width: 2, height: 2), 0) } }
        #expect(canvas.pixels.changes(since: old) == nil, "40 areas become one, and that is the whole picture")
        for (count, wanted) in [(20, 20), (0, 0)] {
            let canvas = Canvas(1470, 956)
            let old = canvas.pixels
            for index in 0..<count { canvas.fill(PixelArea(x: index % 5 * 288, y: index / 5 * 224, width: 2, height: 2), 0) }
            #expect(canvas.pixels.changes(since: old)?.count == wanted)
        }
    }

    @Test func whenMostHasChangedAFullPictureIsBetter() {
        let canvas = Canvas(640, 480)
        let old = canvas.pixels
        canvas.fill(PixelArea(x: 0, y: 0, width: 640, height: 256), 0.5)
        #expect(canvas.pixels.changes(since: old) == [PixelArea(x: 0, y: 0, width: 640, height: 256)])
        canvas.fill(PixelArea(x: 0, y: 0, width: 640, height: 320), 0.5)
        #expect(canvas.pixels.changes(since: old) == nil)
    }

    @Test func picturesOfAnotherSizeCannotBeCompared() {
        #expect(Canvas(64, 64).pixels.changes(since: Canvas(64, 65).pixels) == nil)
        #expect(Canvas(64, 64).pixels.changes(since: Canvas(65, 64).pixels) == nil)
    }

    @Test func aLimitKeepsTheShapeAndNeverMakesAPictureLarger() {
        let limit = PictureSize(width: 1280, height: 800)
        for (width, height, wanted) in [
            (1470, 956, (1230, 800)), (1600, 900, (1280, 720)), (900, 1600, (450, 800)), (1280, 800, (1280, 800)), (100, 50, (100, 50)),
        ] {
            let size = Pixels.size(of: Canvas(width, height).image, within: limit)
            #expect((size.width, size.height) == wanted)
        }
    }
}

/// The pictures as they leave, and as the server puts them together again.
struct EncodedAreasTests {
    private func open(_ data: Data) throws -> CGImage {
        let source = try #require(CGImageSourceCreateWithData(data as CFData, nil))
        return try #require(CGImageSourceCreateImageAtIndex(source, 0, nil))
    }

    private func order(_ basis: PictureBasis? = nil, within limit: PictureSize? = nil) -> PictureOrder {
        var order = PictureOrder(maxBytes: 1 << 20)
        (order.isFollowed, order.basis, order.limit) = (true, basis, limit)
        return order
    }

    private func distance(_ one: CGImage, _ other: CGImage) -> (mean: Double, most: Int) {
        let far = zip(PixelsTests.colors(one), PixelsTests.colors(other)).map { abs(Int($0) - Int($1)) }
        return (Double(far.reduce(0, +)) / Double(far.count), far.max() ?? 0)
    }

    @Test func aTypedLineCostsLittleAndTheServerSeesTheNewScreen() throws {
        let canvas = Canvas(1470, 956)
        canvas.write(lines: 0..<60, seed: 1)
        let first = try #require(JPEGEncoder.make(canvas.image, order()))
        guard case .whole(let whole, let size) = first.content else { return #expect(Bool(false), "a full one has to go first") }
        #expect(size == PictureSize(width: 1470, height: 956))
        // Something was there, and is gone now, as after an app was hidden.
        canvas.fill(PixelArea(x: 400, y: 300, width: 200, height: 40), 0.95)
        let second = try #require(JPEGEncoder.make(canvas.image, order(first.basis)))
        guard case .areas(let areas) = second.content else { return #expect(Bool(false), "little changed") }
        #expect(!areas.isEmpty && areas.reduce(0) { $0 + $1.data.count } * 10 < whole.count)
        let parts = try areas.map { area in
            let image = try open(area.data)
            #expect((image.width, image.height) == (area.width, area.height))
            return (PixelArea(x: area.x, y: area.y, width: area.width, height: area.height), image)
        }
        let seen = PixelsTests.laid(parts, over: try open(whole))
        let direct = try #require(JPEGEncoder.whole(canvas.image, maxBytes: 1 << 20))
        let (far, usual) = (distance(seen, canvas.image), distance(try open(direct.data), canvas.image))
        #expect(far.mean <= usual.mean * 1.05 && far.most <= usual.most + 40, "\(far) instead of \(usual)")
        guard case .areas([]) = JPEGEncoder.make(canvas.image, order(second.basis))?.content else {
            return #expect(Bool(false), "nothing changed, and that is said")
        }
    }

    @Test func areasThatSaveLittleBecomeAFullPicture() throws {
        let canvas = Canvas(800, 600)
        let first = try #require(JPEGEncoder.make(canvas.image, order()))
        canvas.write(lines: 0..<18, seed: 2)
        let second = try #require(JPEGEncoder.make(canvas.image, order(first.basis)))
        guard case .whole = second.content else { return #expect(Bool(false), "it is larger than the empty screen before") }
        canvas.write(lines: 0..<2, seed: 3)
        guard case .areas = JPEGEncoder.make(canvas.image, order(second.basis))?.content else {
            return #expect(Bool(false), "now there is something to compare with")
        }
    }

    /// Areas are in the pixels of the picture before, so there must be one in the same pixels.
    @Test func aPictureThatHadToShrinkIsFollowedByAFullOne() throws {
        let canvas = Canvas(1470, 956)
        canvas.write(lines: 0..<60, seed: 1)
        var small = order()
        small.maxBytes = 50_000
        let made = try #require(JPEGEncoder.make(canvas.image, small))
        guard case .still(let data) = made.content else { return #expect(Bool(false), "it cannot be followed") }
        #expect(made.basis == nil && data.count <= 50_000)
    }

    @Test func theLimitHoldsForFullPicturesAndForAreas() throws {
        let limit = PictureSize(width: 1280, height: 800)
        let canvas = Canvas(1470, 956)
        canvas.write(lines: 0..<60, seed: 1)
        var alone = PictureOrder(maxBytes: 1 << 20)
        alone.limit = limit
        guard case .still(let still) = try #require(JPEGEncoder.make(canvas.image, alone)).content else {
            return #expect(Bool(false), "the server takes no areas")
        }
        #expect(try open(still).width == 1230)
        let first = try #require(JPEGEncoder.make(canvas.image, order(within: limit)))
        guard case .whole(let whole, PictureSize(width: 1230, height: 800)) = first.content else {
            return #expect(Bool(false), "\(first.content)")
        }
        #expect(try open(whole).height == 800)
        canvas.fill(PixelArea(x: 1400, y: 900, width: 70, height: 56), 0.2)
        guard case .areas(let areas) = JPEGEncoder.make(canvas.image, order(first.basis, within: limit))?.content else {
            return #expect(Bool(false), "little changed")
        }
        #expect(!areas.isEmpty && areas.allSatisfy { $0.x + $0.width <= 1230 && $0.y + $0.height <= 800 })
        // Another limit is another picture.
        guard case .whole = JPEGEncoder.make(canvas.image, order(first.basis))?.content else {
            return #expect(Bool(false), "the sizes differ")
        }
    }
}

/// When too much changed for areas, the part that matters goes first.
struct FocusTests {
    private func order(_ basis: PictureBasis?, focus: [ScreenPart]) -> PictureOrder {
        var order = PictureOrder(maxBytes: 1 << 20)
        (order.isFollowed, order.basis, order.focus) = (true, basis, focus)
        return order
    }

    /// A screen full of text that changes everywhere at once.
    private func changedEverywhere() throws -> (canvas: Canvas, first: EncodedPicture) {
        let canvas = Canvas(1280, 800)
        canvas.write(lines: 0..<50, seed: 1)
        let first = try #require(JPEGEncoder.make(canvas.image, order(nil, focus: [])))
        canvas.write(lines: 0..<50, seed: 2)
        return (canvas, first)
    }

    @Test func withoutAPartThatMattersEverythingGoesAsAFullPicture() throws {
        let (canvas, first) = try changedEverywhere()
        let second = try #require(JPEGEncoder.make(canvas.image, order(first.basis, focus: [])))
        guard case .whole = second.content else { return #expect(Bool(false), "\(second.content)") }
        #expect(!second.isPartial)
    }

    @Test func thePartThatMattersGoesFirstAndTheRestWithTheNextPicture() throws {
        let (canvas, first) = try changedEverywhere()
        guard case .whole(let whole, _) = first.content else { return #expect(Bool(false), "a full one goes first") }
        let focus = ScreenPart(x: 250, y: 250, width: 250, height: 250)
        let second = try #require(JPEGEncoder.make(canvas.image, order(first.basis, focus: [focus])))
        guard case .areas(let areas) = second.content else { return #expect(Bool(false), "\(second.content)") }
        #expect(second.isPartial && !areas.isEmpty)
        #expect(areas.reduce(0) { $0 + $1.data.count } * 4 < whole.count)
        // 320...640 and 200...400 in pixels, and the squares that the encoder works in.
        #expect(areas.allSatisfy { $0.x >= 320 && $0.x + $0.width <= 640 && $0.y >= 192 && $0.y + $0.height <= 416 })
        // What was left out is still found.
        let third = try #require(JPEGEncoder.make(canvas.image, order(second.basis, focus: [focus])))
        guard case .whole = third.content else { return #expect(Bool(false), "the rest is most of the screen: \(third.content)") }
        #expect(!third.isPartial)
        guard case .areas([]) = JPEGEncoder.make(canvas.image, order(third.basis, focus: [focus]))?.content else {
            return #expect(Bool(false), "now the server has it all")
        }
    }

    @Test func aPartWhereNothingChangedSendsNothingFirst() throws {
        let canvas = Canvas(1280, 800)
        canvas.write(lines: 0..<50, seed: 1)
        let first = try #require(JPEGEncoder.make(canvas.image, order(nil, focus: [])))
        canvas.write(lines: 12..<52, seed: 2)
        let above = ScreenPart(x: 0, y: 0, width: 1000, height: 200)
        let second = try #require(JPEGEncoder.make(canvas.image, order(first.basis, focus: [above])))
        guard case .whole = second.content else { return #expect(Bool(false), "\(second.content)") }
    }

    @Test func aPartThatIsNearlyTheWholeScreenIsNoShortcut() throws {
        let (canvas, first) = try changedEverywhere()
        let second = try #require(JPEGEncoder.make(canvas.image, order(first.basis, focus: [ScreenPart(x: 0, y: 0, width: 1000, height: 900)])))
        guard case .whole = second.content else { return #expect(Bool(false), "\(second.content)") }
    }

    @Test(arguments: [
        ScreenPart(x: -500, y: -500, width: 100, height: 100), ScreenPart(x: 990, y: 990, width: 5000, height: 5000),
        ScreenPart(x: .nan, y: 0, width: 10, height: 10), ScreenPart(x: 0, y: 0, width: .infinity, height: 10), ScreenPart(x: 5, y: 5, width: 0, height: -3),
    ]) func aStrangePartIsNoProblem(_ part: ScreenPart) throws {
        let (canvas, first) = try changedEverywhere()
        #expect(JPEGEncoder.make(canvas.image, order(first.basis, focus: [part])) != nil)
    }

    @Test func patchedPixelsAreTheNewOnesOnlyInTheAreas() {
        let (old, new) = (Canvas(64, 64), Canvas(64, 64))
        new.fill(PixelArea(x: 0, y: 0, width: 64, height: 64), 0.1)
        let area = PixelArea(x: 32, y: 0, width: 32, height: 32)
        let patched = old.pixels.patched(with: new.pixels, in: [area])
        #expect(patched?.changes(since: new.pixels).map { Set($0) } != [])
        #expect(patched?.allChanges(since: old.pixels) == [area])
        #expect(old.pixels.patched(with: Canvas(32, 32).pixels, in: [area]) == nil)
    }
}
