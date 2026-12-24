import CoreGraphics
import Foundation
import ImageIO

@MainActor public protocol PictureEncoding: AnyObject {
    /// Gives nothing if the picture cannot be made small enough.
    func encode(_ image: CGImage, maxBytes: Int, reply: @escaping @MainActor (Data?) -> Void)
}

/// Makes JPEG pictures away from the main thread. It writes no file and keeps no picture.
@MainActor public final class JPEGEncoder: PictureEncoding {
    public init() {}

    public func encode(_ image: CGImage, maxBytes: Int, reply: @escaping @MainActor (Data?) -> Void) {
        Task.detached(priority: .userInitiated) {
            let data = Self.jpeg(image, maxBytes: maxBytes)
            await reply(data)
        }
    }

    /// The first try is good enough to read small text. After that it takes less detail, and then fewer pixels.
    nonisolated private static let tries: [(quality: Double, scale: Double)] = [(0.7, 1), (0.5, 1), (0.35, 1), (0.4, 0.75), (0.4, 0.5), (0.3, 0.3)]

    nonisolated static func jpeg(_ image: CGImage, maxBytes: Int) -> Data? {
        for (quality, scale) in tries {
            let data = NSMutableData()
            guard let file = CGImageDestinationCreateWithData(data, "public.jpeg" as CFString, 1, nil) else { return nil }
            var how: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: quality]
            if scale < 1 { how[kCGImageDestinationImageMaxPixelSize] = Int(Double(max(image.width, image.height)) * scale) }
            CGImageDestinationAddImage(file, image, how as CFDictionary)
            guard CGImageDestinationFinalize(file) else { return nil }
            if data.length <= maxBytes { return data as Data }
        }
        return nil
    }
}
