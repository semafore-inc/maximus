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

/// Decides what happens to each picture from the system. Holds no pictures.
struct PictureGate {
    enum Verdict: Equatable {
        /// Send it, under this number.
        case send(Int, isFull: Bool)
        /// Drop it, and look again at which apps to leave out.
        case lookAgain
        case giveUp
    }

    /// What was left out until now, or not, must not stay in the server's picture. So the next one is sent in full.
    var privacy = Privacy(leftOut: []) { didSet { isFullNext = true } }
    /// Keeps counting up, also after a reconnection, as the contract asks.
    private var number = 0
    private var isFullNext = true
    private var heldBack = 0

    /// About five seconds of pictures.
    static let patience = 50

    mutating func restart() {
        heldBack = 0
        privacy = Privacy(leftOut: [])
    }

    mutating func judge(running: [(pid: pid_t, bundle: String?)], hidden: Set<String>, own: pid_t) -> Verdict {
        guard privacy.allows(running: running, hidden: hidden, own: own) else {
            heldBack += 1
            return heldBack < Self.patience ? .lookAgain : .giveUp
        }
        heldBack = 0
        number += 1
        defer { isFullNext = false }
        return .send(number, isFull: isFullNext)
    }
}

/// The real screen, through ScreenCaptureKit. The system removes hidden apps and Maximus's own windows before it makes
/// each picture, so they are never in Maximus's memory either.
@MainActor public final class ScreenCapture: NSObject, ScreenCapturing {
    public var onFrame: ((CapturedFrame) -> Void)?
    public var onFailure: ((CaptureFailure) -> Void)?
    public var onMissing: (() -> Void)?
    private let hidden: @MainActor () -> Set<String>
    private var stream: SCStream?
    private var receiver: Receiver?
    private var gate = PictureGate()
    private var wanted = false
    /// Goes up with every start and stop, so nothing from an older stream counts.
    private var turn = 0
    private var isRefreshing = false

    public init(hidden: @escaping @MainActor () -> Set<String>) { self.hidden = hidden }

    public static var isAllowed: Bool { CGPreflightScreenCaptureAccess() }

    public func start() {
        guard !wanted else { return }
        wanted = true
        turn += 1
        gate.restart()
        let mine = turn
        Task { await open(mine) }
    }

    public func stop() {
        wanted = false
        turn += 1
        let old = stream
        stream = nil
        receiver = nil
        gate.privacy = Privacy(leftOut: [])
        Task { try? await old?.stopCapture() }
    }

    /// Without the sound of the Mac. Only what the microphone hears in the room may answer a question.
    static func settings(for size: CGSize) -> SCStreamConfiguration {
        let settings = SCStreamConfiguration()
        let scale = min(1, 1600 / max(size.width, size.height))
        settings.width = Int(size.width * scale)
        settings.height = Int(size.height * scale)
        settings.minimumFrameInterval = CMTime(value: 1, timescale: 10)
        settings.queueDepth = 3
        settings.showsCursor = false
        settings.capturesAudio = false
        return settings
    }

    private func open(_ mine: Int) async {
        guard Self.isAllowed else { return fail(CaptureFailure("Screen Recording is not allowed yet", .lasting), mine) }
        do {
            let (filter, privacy, size) = try await makeFilter()
            guard turn == mine, stream == nil else { return }
            let receiver = Receiver { [weak self] image, changed, taken, sketch in
                self?.received(image, changed, taken, mine, sketch)
            }
                failed: { [weak self] in self?.fail($0, mine) }
                missed: { [weak self] in if self?.turn == mine { self?.onMissing?() } }
            let stream = SCStream(filter: filter, configuration: Self.settings(for: size), delegate: receiver)
            try stream.addStreamOutput(receiver, type: .screen, sampleHandlerQueue: receiver.queue)
            self.stream = stream
            self.receiver = receiver
            gate.privacy = privacy
            try await stream.startCapture()
            if self.stream !== stream { try? await stream.stopCapture() }
        } catch {
            fail(CaptureFailure("The screen could not be read", error), mine)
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

    func received(_ image: CGImage, _ changed: [CGRect], _ takenAt: UInt64?, _ mine: Int, _ sketch: ScreenSketch? = nil) {
        guard turn == mine else { return }
        let running = NSWorkspace.shared.runningApplications.map { ($0.processIdentifier, $0.bundleIdentifier) }
        switch gate.judge(running: running, hidden: hidden(), own: ProcessInfo.processInfo.processIdentifier) {
        case .send(let number, let isFull):
            onFrame?(CapturedFrame(
                number: number, display: 1, image: image, changed: isFull ? [] : changed, isFull: isFull, takenAt: takenAt,
                sketch: sketch))
        case .lookAgain:
            onMissing?()
            refresh()
        // Better to say so than to look at nothing without a word.
        case .giveUp:
            fail(
                CaptureFailure("An app you hid could not be left out of the picture, so nothing is sent. Quit that app and try again", .lasting), mine)
        }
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
            if self.stream === stream { gate.privacy = next }
        }
    }

    private func fail(_ failure: CaptureFailure, _ mine: Int) {
        guard turn == mine else { return }
        stop()
        onFailure?(failure)
    }
}

extension CaptureFailure {
    /// Goes by the code, because the words are in the person's language.
    init(_ what: String, _ error: any Error) {
        switch (error as? SCStreamError)?.code {
        case .userStopped: self.init("You ended the pictures of your screen with the button of macOS. Press Continue to go on.", .ended)
        case .userDeclined, .missingEntitlements: self.init("\(what): \(error.localizedDescription)", .lasting)
        default: self.init("\(what): \(error.localizedDescription)", .passing)
        }
    }
}

final class Receiver: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    let queue = DispatchQueue(label: "maximus.screen", qos: .userInitiated)
    private let received: @MainActor (CGImage, [CGRect], UInt64?, ScreenSketch?) -> Void
    private let failed: @MainActor (CaptureFailure) -> Void
    private let missed: @MainActor () -> Void
    /// Keeps nothing of a picture once it is made.
    private let context = CIContext(options: [.cacheIntermediates: false])

    init(
        received: @escaping @MainActor (CGImage, [CGRect], UInt64?, ScreenSketch?) -> Void, failed: @escaping @MainActor (CaptureFailure) -> Void,
        missed: @escaping @MainActor () -> Void = {}
    ) {
        self.received = received
        self.failed = failed
        self.missed = missed
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer buffer: CMSampleBuffer, of type: SCStreamOutputType) {
        if type == .screen { receive(buffer) }
    }

    /// Only a complete new picture counts. The system also reports that nothing changed.
    func receive(_ buffer: CMSampleBuffer) {
        guard
            let info = (CMSampleBufferGetSampleAttachmentsArray(buffer, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]])?.first,
            let status = info[.status] as? Int, SCFrameStatus(rawValue: status) == .complete
        else { return }
        guard let picture = buffer.imageBuffer.map({ CIImage(cvPixelBuffer: $0) }), let image = context.createCGImage(picture, from: picture.extent)
        else {
            Task { @MainActor in missed() }
            return
        }
        let changed = ((info[.dirtyRects] as? [Any]) ?? []).compactMap { item -> CGRect? in
            CGRect(dictionaryRepresentation: item as! CFDictionary)
        }
        let taken = Self.time(of: buffer)
        let sketch = ScreenSketch(image)
        Task { @MainActor in received(image, changed, taken, sketch) }
    }

    /// The system's clock for media stands still during sleep, and the device's clock goes on. A time that cannot be right is none.
    static func time(of buffer: CMSampleBuffer) -> UInt64? {
        let time = buffer.presentationTimeStamp
        guard time.isNumeric, time.seconds > 0 else { return nil }
        let (ms, now) = (SystemClock.time(awakeMs: time.seconds * 1000), SystemClock.now)
        return ms <= now + 1 && ms + 10_000 > now ? min(ms, now) : nil
    }

    func stream(_ stream: SCStream, didStopWithError error: any Error) { stopped(error) }

    func stopped(_ error: any Error) {
        let failure = CaptureFailure("The system stopped the screen picture", error)
        Task { @MainActor in failed(failure) }
    }
}
