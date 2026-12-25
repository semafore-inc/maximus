import CoreGraphics
import Foundation
import ImageIO
import MaximusDemo
import Testing

@testable import MaximusLink

@MainActor struct PictureEncoderTests {
    /// Made-up noise is the hardest thing to make small.
    private func noise(_ width: Int, _ height: Int) throws -> CGImage {
        var state: UInt32 = 7
        let bytes = (0..<width * height * 4).map { _ -> UInt8 in
            state = state &* 1_664_525 &+ 1_013_904_223
            return UInt8(state >> 24)
        }
        let source = try #require(CGDataProvider(data: Data(bytes) as CFData))
        return try #require(
            CGImage(
                width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: width * 4,
                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipLast.rawValue),
                provider: source, decode: nil, shouldInterpolate: false, intent: .defaultIntent))
    }

    private func size(_ data: Data) throws -> (Int, Int) {
        let source = try #require(CGImageSourceCreateWithData(data as CFData, nil))
        let image = try #require(CGImageSourceCreateImageAtIndex(source, 0, nil))
        return (image.width, image.height)
    }

    @Test func aPictureBecomesAJPEGOfTheSameSize() throws {
        let data = try #require(JPEGEncoder.whole(noise(320, 200), maxBytes: 1 << 20)).data
        #expect(data.starts(with: [0xFF, 0xD8, 0xFF]))
        #expect(try size(data) == (320, 200))
    }

    @Test func aBusyPictureIsMadeToFit() throws {
        let image = try noise(1600, 1000)
        for limit in [1 << 20, 256 << 10] {
            let data = try #require(JPEGEncoder.whole(image, maxBytes: limit)).data
            #expect(data.count <= limit)
        }
        #expect(JPEGEncoder.whole(image, maxBytes: 1000) == nil)
    }

    @Test func theAnswerComesBackToTheMainThread() async throws {
        let image = try #require(FakeScreen.picture(shade: 0.5, size: 64))
        let encoder = JPEGEncoder()
        let content = await withCheckedContinuation { done in
            encoder.encode(image, PictureOrder(maxBytes: 1 << 20)) { made in
                MainActor.preconditionIsolated()
                done.resume(returning: made?.content)
            }
        }
        guard case .still = content else { return #expect(Bool(false), "nobody asked for areas") }
    }
}
