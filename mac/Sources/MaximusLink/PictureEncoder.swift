import CoreGraphics
import Foundation
import ImageIO
import MaximusKit

/// What the next picture is compared with: the last one that was handed over.
public struct PictureBasis: Sendable {
    let pixels: Pixels
    /// How large the last full picture was.
    let wholeBytes: Int
}

/// A picture that is ready to leave.
public struct EncodedPicture: Sendable {
    public let content: WirePicture
    /// For the picture after this one. Nothing if that has to be a full one.
    let basis: PictureBasis?
    /// These areas hold only the part that matters most. The rest has changed too, and has to follow.
    public let isPartial: Bool

    public init(_ content: WirePicture, basis: PictureBasis? = nil, isPartial: Bool = false) {
        self.content = content
        self.basis = basis
        self.isPartial = isPartial
    }
}

/// How a picture has to be made.
public struct PictureOrder: Sendable {
    public var maxBytes: Int
    /// The server takes no larger one. A picture that is made smaller keeps its shape.
    public var limit: PictureSize?
    /// Whether later pictures may be sent as what changed since this one.
    public var isFollowed = false
    /// Only what changed since then is needed. Without it, the picture has to be a full one.
    public var basis: PictureBasis?
    /// If too much changed for areas, what changed in these parts goes first, and the rest with the next picture.
    public var focus: [ScreenPart] = []

    public init(maxBytes: Int) { self.maxBytes = maxBytes }
}

@MainActor public protocol PictureEncoding: AnyObject {
    /// Gives nothing if the picture cannot be made small enough.
    func encode(_ image: CGImage, _ order: PictureOrder, reply: @escaping @MainActor (EncodedPicture?) -> Void)
}

/// Makes JPEG pictures away from the main thread. It writes no file and keeps no picture.
@MainActor public final class JPEGEncoder: PictureEncoding {
    public init() {}

    public func encode(_ image: CGImage, _ order: PictureOrder, reply: @escaping @MainActor (EncodedPicture?) -> Void) {
        Task.detached(priority: .userInitiated) {
            let made = Self.make(image, order)
            await reply(made)
        }
    }

    /// If the areas are not clearly smaller than the last full picture, a new full one is worth more: the next areas can
    /// build on it for longer.
    nonisolated static let clearlySmaller = 0.75

    nonisolated static func make(_ image: CGImage, _ order: PictureOrder) -> EncodedPicture? {
        guard order.isFollowed || Pixels.size(of: image, within: order.limit) != Pixels.size(of: image, within: nil) else {
            return whole(image, maxBytes: order.maxBytes).map { EncodedPicture(.still($0.data)) }
        }
        guard let pixels = Pixels(image, within: order.limit), let picture = pixels.image else { return nil }
        if order.isFollowed, let basis = order.basis, let areas = areas(of: picture, pixels, since: basis, order.maxBytes) {
            return EncodedPicture(.areas(areas), basis: PictureBasis(pixels: pixels, wholeBytes: basis.wholeBytes))
        }
        if order.isFollowed, let basis = order.basis, let first = focused(picture, pixels, since: basis, order) { return first }
        guard let whole = whole(picture, maxBytes: order.maxBytes) else { return nil }
        // Areas could not be laid on a picture that was made smaller to fit.
        guard order.isFollowed, !whole.isSmaller else { return EncodedPicture(.still(whole.data)) }
        return EncodedPicture(
            .whole(whole.data, PictureSize(width: pixels.width, height: pixels.height)),
            basis: PictureBasis(pixels: pixels, wholeBytes: whole.data.count))
    }

    /// A part that is larger than this share of the picture saves too little to be worth a picture of its own.
    nonisolated static let mostFocus = 0.5

    /// Too much changed for areas, and a full picture takes long to make and to send. What changed where it matters goes
    /// first. The server then has a picture in which the rest is still old, until the next one brings it.
    ///
    /// - Returns: nothing if nothing changed there, or if it would save little.
    nonisolated private static func focused(
        _ picture: CGImage, _ pixels: Pixels, since basis: PictureBasis, _ order: PictureOrder
    ) -> EncodedPicture? {
        let parts = order.focus.compactMap { PixelArea($0, in: pixels) }
        guard !parts.isEmpty, let changes = pixels.allChanges(since: basis.pixels) else { return nil }
        let first = Pixels.joined(parts.prefix(Pixels.mostAreas).flatMap { part in changes.compactMap { $0.intersection(part) } })
        let share = Double(first.reduce(0) { $0 + $1.pixels }) / Double(pixels.width * pixels.height)
        guard !first.isEmpty, share <= mostFocus, let areas = encoded(first, of: picture, basis, order.maxBytes),
            let patched = basis.pixels.patched(with: pixels, in: first)
        else { return nil }
        let isAll = pixels.allChanges(since: patched)?.isEmpty ?? false
        return EncodedPicture(.areas(areas), basis: PictureBasis(pixels: patched, wholeBytes: basis.wholeBytes), isPartial: !isAll)
    }

    /// Nothing if a full picture is better.
    nonisolated private static func areas(
        of picture: CGImage, _ pixels: Pixels, since basis: PictureBasis, _ maxBytes: Int
    ) -> [PictureArea]? {
        guard let changes = pixels.changes(since: basis.pixels) else { return nil }
        return encoded(changes, of: picture, basis, maxBytes)
    }

    nonisolated private static func encoded(
        _ changes: [PixelArea], of picture: CGImage, _ basis: PictureBasis, _ maxBytes: Int
    ) -> [PictureArea]? {
        let most = min(Double(maxBytes), clearlySmaller * Double(basis.wholeBytes))
        var areas: [PictureArea] = []
        var bytes = 0
        for area in changes {
            guard let part = picture.cropping(to: area.rect), let data = jpeg(part, quality: tries[0].quality, side: nil) else {
                return nil
            }
            bytes += data.count
            guard Double(bytes) <= most else { return nil }
            areas.append(PictureArea(x: area.x, y: area.y, width: area.width, height: area.height, data: data))
        }
        return areas
    }

    /// The first try is good enough to read small text. After that it takes less detail, and then fewer pixels.
    nonisolated private static let tries: [(quality: Double, scale: Double)] = [
        (0.7, 1), (0.5, 1), (0.35, 1), (0.4, 0.75), (0.4, 0.5), (0.3, 0.3),
    ]

    nonisolated static func whole(_ image: CGImage, maxBytes: Int) -> (data: Data, isSmaller: Bool)? {
        for (quality, scale) in tries {
            let side = scale < 1 ? Int(Double(max(image.width, image.height)) * scale) : nil
            guard let data = jpeg(image, quality: quality, side: side) else { return nil }
            if data.count <= maxBytes { return (data, side != nil) }
        }
        return nil
    }

    nonisolated private static func jpeg(_ image: CGImage, quality: Double, side: Int?) -> Data? {
        let data = NSMutableData()
        guard let file = CGImageDestinationCreateWithData(data, "public.jpeg" as CFString, 1, nil) else { return nil }
        var how: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: quality]
        if let side { how[kCGImageDestinationImageMaxPixelSize] = side }
        CGImageDestinationAddImage(file, image, how as CFDictionary)
        return CGImageDestinationFinalize(file) ? data as Data : nil
    }
}
