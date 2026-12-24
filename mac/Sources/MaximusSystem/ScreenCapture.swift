import AppKit
import CoreImage
import CoreMedia
import Foundation
import MaximusKit
import ScreenCaptureKit

/// Decides whether a picture may leave the capture code.
struct Privacy: Sendable, Equatable {
    /// Processes that were left out when the picture was made.
    let leftOut: Set<pid_t>

    /// An app that opened after the last look at the list could be in the picture, so the picture is dropped.
    func allows(running: [(pid: pid_t, bundle: String?)], hidden: Set<String>, own: pid_t) -> Bool {
        leftOut.contains(own)
            && running.allSatisfy { app in !(app.bundle.map(hidden.contains) ?? false) || leftOut.contains(app.pid) }
    }
}

/// The real screen, through ScreenCaptureKit. The system removes hidden apps and Maximus's own windows before it makes
/// each picture, so they are never in Maximus's memory either.
@MainActor public final class ScreenCapture: NSObject, ScreenCapturing {
    public var onFrame: ((CapturedFrame) -> Void)?
    public var onFailure: ((String) -> Void)?
    private let hidden: @MainActor () -> Set<String>
    private var stream: SCStream?
    private var receiver: Receiver?
    private var privacy = Privacy(leftOut: [])
    private var wanted = false
    /// Goes up with every start and stop, so nothing from an older stream counts.
    private var turn = 0
    private var heldBack = 0
    private var isRefreshing = false
    /// Keeps counting up, also after a reconnection, as the contract asks.
    private var number = 0
    private var sinceFull = 0

    public init(hidden: @escaping @MainActor () -> Set<String>) { self.hidden = hidden }

    public static var isAllowed: Bool { CGPreflightScreenCaptureAccess() }

    public func start() {
        guard !wanted else { return }
        wanted = true
        turn += 1
        sinceFull = 0
        heldBack = 0
        let mine = turn
        Task { await open(mine) }
    }

    public func stop() {
        wanted = false
        turn += 1
        let old = stream
        stream = nil
        receiver = nil
        privacy = Privacy(leftOut: [])
        Task { try? await old?.stopCapture() }
    }

    private func open(_ mine: Int) async {
        guard Self.isAllowed else { return fail("Screen Recording is not allowed yet", mine) }
        do {
            let (filter, privacy, size) = try await makeFilter()
            guard turn == mine, stream == nil else { return }
            let settings = SCStreamConfiguration()
            let scale = min(1, 1600 / max(size.width, size.height))
            settings.width = Int(size.width * scale)
            settings.height = Int(size.height * scale)
            settings.minimumFrameInterval = CMTime(value: 1, timescale: 10)
            settings.queueDepth = 3
            settings.showsCursor = false
            settings.capturesAudio = false
            let receiver = Receiver { [weak self] image, changed in self?.received(image, changed, mine) }
                failed: { [weak self] reason in self?.fail(reason, mine) }
            let stream = SCStream(filter: filter, configuration: settings, delegate: receiver)
            try stream.addStreamOutput(receiver, type: .screen, sampleHandlerQueue: receiver.queue)
            self.stream = stream
            self.receiver = receiver
            self.privacy = privacy
            try await stream.startCapture()
            if self.stream !== stream { try? await stream.stopCapture() }
        } catch {
            fail("The screen could not be read: \(error.localizedDescription)", mine)
        }
    }

    private func makeFilter() async throws -> (SCContentFilter, Privacy, CGSize) {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) else {
            throw CocoaError(.featureUnsupported)
        }
        let names = hidden()
        let own = ProcessInfo.processInfo.processIdentifier
        let out = content.applications.filter { $0.processID == own || names.contains($0.bundleIdentifier) }
        return (
            SCContentFilter(display: display, excludingApplications: out, exceptingWindows: []),
            Privacy(leftOut: Set(out.map(\.processID))), CGSize(width: display.width, height: display.height)
        )
    }

    private func received(_ image: CGImage, _ changed: [CGRect], _ mine: Int) {
        guard turn == mine else { return }
        let running = NSWorkspace.shared.runningApplications.map { ($0.processIdentifier, $0.bundleIdentifier) }
        guard privacy.allows(running: running, hidden: hidden(), own: ProcessInfo.processInfo.processIdentifier) else {
            heldBack += 1
            // About five seconds. Better to say so than to look at nothing without a word.
            guard heldBack < 50 else {
                return fail("An app you hid could not be left out of the picture, so nothing is sent. Quit that app and try again", mine)
            }
            return refresh()
        }
        heldBack = 0
        number += 1
        // A full picture now and then, so that a lost one does no lasting harm.
        let isFull = sinceFull == 0
        sinceFull = (sinceFull + 1) % 30
        onFrame?(CapturedFrame(number: number, display: 1, image: image, changed: isFull ? [] : changed, isFull: isFull))
    }

    private func refresh() {
        guard !isRefreshing, let stream else { return }
        isRefreshing = true
        Task {
            defer { isRefreshing = false }
            guard let (filter, next, _) = try? await makeFilter() else { return }
            guard (try? await stream.updateContentFilter(filter)) != nil else { return }
            // Pictures made before the change may still be on their way.
            try? await Task.sleep(for: .milliseconds(250))
            if self.stream === stream { privacy = next }
        }
    }

    private func fail(_ reason: String, _ mine: Int) {
        guard turn == mine else { return }
        stop()
        onFailure?(reason)
    }
}

private final class Receiver: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    let queue = DispatchQueue(label: "maximus.screen", qos: .userInitiated)
    private let received: @MainActor (CGImage, [CGRect]) -> Void
    private let failed: @MainActor (String) -> Void
    private let context = CIContext()

    init(
        received: @escaping @MainActor (CGImage, [CGRect]) -> Void, failed: @escaping @MainActor (String) -> Void
    ) {
        self.received = received
        self.failed = failed
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer buffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, let pixels = buffer.imageBuffer,
            let info = (CMSampleBufferGetSampleAttachmentsArray(buffer, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]])?.first,
            let status = info[.status] as? Int, SCFrameStatus(rawValue: status) == .complete
        else { return }
        let picture = CIImage(cvPixelBuffer: pixels)
        guard let image = context.createCGImage(picture, from: picture.extent) else { return }
        let changed = ((info[.dirtyRects] as? [Any]) ?? []).compactMap { item -> CGRect? in
            CGRect(dictionaryRepresentation: item as! CFDictionary)
        }
        Task { @MainActor in received(image, changed) }
    }

    func stream(_ stream: SCStream, didStopWithError error: any Error) {
        let reason = error.localizedDescription
        Task { @MainActor in failed("The system stopped the screen picture: \(reason)") }
    }
}
