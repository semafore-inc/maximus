// Draws the app's icon, the M from the bar, in every size that macOS wants.
//
//   swift App/Icon.swift <new folder ending in .iconset>
import AppKit

func picture(_ pixels: Int) -> Data? {
    guard
        let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4,
            hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
        let context = NSGraphicsContext(bitmapImageRep: bitmap)
    else { return nil }
    NSGraphicsContext.saveGraphicsState()
    defer { NSGraphicsContext.restoreGraphicsState() }
    NSGraphicsContext.current = context
    // Apple leaves a margin around the shape: 824 of 1024 points.
    let side = CGFloat(pixels) * 824 / 1024
    let edge = (CGFloat(pixels) - side) / 2
    NSColor(srgbRed: 0.114, green: 0.122, blue: 0.137, alpha: 1).setFill()
    NSBezierPath(roundedRect: NSRect(x: edge, y: edge, width: side, height: side), xRadius: side * 0.225, yRadius: side * 0.225).fill()

    let unit = side / 26
    func stroke(_ points: [(CGFloat, CGFloat)], _ color: NSColor) {
        let path = NSBezierPath()
        for (index, point) in points.enumerated() {
            let place = NSPoint(x: edge + point.0 * unit, y: edge + (26 - point.1) * unit)
            if index == 0 { path.move(to: place) } else { path.line(to: place) }
        }
        (path.lineWidth, path.lineCapStyle, path.lineJoinStyle) = (3.2 * unit, .round, .round)
        color.setStroke()
        path.stroke()
    }
    stroke([(6.5, 19), (6.5, 8.5), (13, 15)], .white)
    stroke([(13, 15), (19.5, 8.5), (19.5, 19)], NSColor(srgbRed: 1, green: 0.49, blue: 0.67, alpha: 1))
    return bitmap.representation(using: .png, properties: [:])
}

guard CommandLine.arguments.count == 2 else {
    print("usage: swift Icon.swift <new folder ending in .iconset>")
    exit(2)
}
let folder = URL(fileURLWithPath: CommandLine.arguments[1])
do {
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    for points in [16, 32, 128, 256, 512] {
        for scale in [1, 2] {
            guard let data = picture(points * scale) else { throw CocoaError(.fileWriteUnknown) }
            try data.write(to: folder.appendingPathComponent("icon_\(points)x\(points)\(scale == 2 ? "@2x" : "").png"))
        }
    }
} catch {
    print("The icon could not be drawn: \(error)")
    exit(1)
}
