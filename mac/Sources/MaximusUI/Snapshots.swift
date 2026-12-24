import AppKit
import MaximusDemo
import MaximusKit
import SwiftUI

/// Pictures of Maximus's own windows. Each window draws itself into a bitmap, so the screen is never read.
@MainActor public final class Snapshots {
    private let folder: URL
    private var count = 0
    private var lastKey = ""
    private var timer: Timer?

    public init(folder: URL) {
        self.folder = folder
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    // MARK: While the demo plays

    public func watch(model: AppModel, practice: NSWindow, bar: NSWindow) {
        var steady = 0
        timer = Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                let session = model.session
                let key = "\(model.demo?.server.chapter?.id ?? "none")-\(session.bar.rawValue)\(session.reply.isEmpty ? "" : "-answered")"
                steady = key == self.lastKey ? steady + 1 : 0
                self.lastKey = key
                guard steady == 3 else { return }
                self.save([practice, bar].compactMap { $0.contentView.flatMap(Self.picture) }, as: key)
            }
        }
    }

    private static func picture(_ view: NSView) -> NSImage? {
        guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: bitmap)
        let image = NSImage(size: view.bounds.size)
        image.addRepresentation(bitmap)
        return image
    }

    /// Stacks the bar above the window it talks about.
    private func save(_ images: [NSImage], as name: String) {
        guard !images.isEmpty else { return }
        let width = images.map(\.size.width).max() ?? 0
        let height = images.map(\.size.height).reduce(0, +) + CGFloat(images.count + 1) * 10
        guard
            let bitmap = NSBitmapImageRep(
                bitmapDataPlanes: nil, pixelsWide: Int(width * 2), pixelsHigh: Int(height * 2), bitsPerSample: 8,
                samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)
        else { return }
        bitmap.size = NSSize(width: width, height: height)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        NSColor(white: 0.62, alpha: 1).setFill()
        NSRect(x: 0, y: 0, width: width, height: height).fill()
        var y: CGFloat = 10
        for image in images {
            image.draw(at: NSPoint(x: (width - image.size.width) / 2, y: y), from: .zero, operation: .sourceOver, fraction: 1)
            y += image.size.height + 10
        }
        NSGraphicsContext.restoreGraphicsState()
        count += 1
        let file = folder.appendingPathComponent(String(format: "%02d-%@.png", count, name))
        try? bitmap.representation(using: .png, properties: [:])?.write(to: file)
    }

    // MARK: Without showing anything

    /// Draws the bar in every state, the setup pages and the settings, in light and dark.
    public func renderAll() {
        for dark in [false, true] {
            let tail = dark ? "-dark" : ""
            for (name, chapter, ms) in Self.moments { save([bar(chapter, ms, dark)].compactMap { $0 }, as: "bar-\(name)\(tail)") }
            save([bar("email", 60_000, dark, .larger)].compactMap { $0 }, as: "bar-review-larger-text\(tail)")
            for step in SetupStep.allCases {
                save([draw(SetupView(model: Self.model(), step: step) {}, NSSize(width: 680, height: 420), dark)].compactMap { $0 }, as: "setup-\(step)\(tail)")
            }
            save([draw(SettingsView(model: Self.model()), NSSize(width: 560, height: 900), dark)].compactMap { $0 }, as: "settings\(tail)")
        }
    }

    static let moments: [(name: String, chapter: String?, ms: UInt64)] = [
        ("idle", nil, 0), ("listening", "chart", 1600), ("working", "chart", 2300), ("paused", "takeover", 6200),
        ("offline", "offline", 1500), ("review", "email", 60_000), ("drawings", "drawings", 5000),
    ]

    static func model(clock: ManualClock = ManualClock(), size: TextSize = .standard) -> AppModel {
        var settings = AppSettings()
        settings.textSize = size
        return AppModel(store: MemorySettings(settings), permissions: FakePermissions([.accessibility: .refused]), clock: clock, liveObstacle: "Practice only") { _ in
            throw CocoaError(.featureUnsupported)
        }
    }

    private func bar(_ chapter: String?, _ ms: UInt64, _ dark: Bool, _ size: TextSize = .standard) -> NSImage? {
        let clock = ManualClock()
        let model = Self.model(clock: clock, size: size)
        if let chapter = Story.chapters.first(where: { $0.id == chapter }) { model.demo?.server.play(chapter) }
        clock.advance(by: ms)
        return draw(BarRoot(model: model), nil, dark)
    }

    private func draw(_ view: some View, _ size: NSSize?, _ dark: Bool) -> NSImage? {
        let host = NSHostingView(rootView: view)
        host.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        // A window that is never shown gives the view what it needs to lay itself out.
        let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        window.contentView = host
        host.setFrameSize(size ?? host.fittingSize)
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        return Self.picture(host)
    }
}
