@preconcurrency import AVFoundation
import Foundation
import MaximusKit

/// The real microphone, as 16 kHz mono samples.
@MainActor public final class Microphone: MicrophoneCapturing {
    public var onSamples: (([Float]) -> Void)?
    public var onFailure: ((String) -> Void)?
    public var onGap: (() -> Void)?
    private var engine: AVAudioEngine?
    private var change: (any NSObjectProtocol)?

    public init() {}

    public func start() {
        guard engine == nil else { return }
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
            onFailure?("The microphone is not allowed yet")
            return
        }
        let engine = AVAudioEngine()
        let format = engine.inputNode.outputFormat(forBus: 0)
        guard let converter = SampleConverter(from: format) else {
            onFailure?("No microphone was found")
            return
        }
        engine.inputNode.installTap(
            onBus: 0, bufferSize: 2048, format: format,
            block: Self.tap(converter) { [weak self, weak engine] samples in
                // A block may arrive just after the person muted.
                if let self, let engine, self.engine === engine { onSamples?(samples) }
            })
        do {
            try engine.start()
            self.engine = engine
            follow(engine)
        } catch {
            engine.inputNode.removeTap(onBus: 0)
            onFailure?("The microphone did not start: \(error.localizedDescription)")
        }
    }

    /// Runs on the audio thread, so it must not belong to the main actor: Swift would end the app there.
    nonisolated static func tap(
        _ converter: SampleConverter, deliver: @escaping @MainActor @Sendable ([Float]) -> Void
    ) -> AVAudioNodeTapBlock {
        { @Sendable buffer, _ in
            let samples = converter.convert(buffer)
            guard !samples.isEmpty else { return }
            Task { @MainActor in deliver(samples) }
        }
    }

    /// The engine stops by itself when a headset comes or goes. The bar would still say that it is on.
    private func follow(_ engine: AVAudioEngine) {
        let mine = ObjectIdentifier(engine)
        change = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) {
            [weak self] _ in
            MainActor.assumeIsolated {
                // The notice may have been on its way when the person muted, and must not turn it on again.
                guard let self, self.engine.map(ObjectIdentifier.init) == mine else { return }
                self.stop()
                self.onGap?()
                self.start()
            }
        }
    }

    public func stop() {
        change.map(NotificationCenter.default.removeObserver)
        change = nil
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        engine = nil
    }
}

/// Changes any microphone format to 16 kHz mono.
final class SampleConverter: @unchecked Sendable {
    private let converter: AVAudioConverter
    private let output: AVAudioFormat

    init?(from format: AVAudioFormat) {
        guard format.sampleRate > 0, format.channelCount > 0,
            let output = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16_000, channels: 1, interleaved: false),
            let converter = AVAudioConverter(from: format, to: output)
        else { return nil }
        self.output = output
        self.converter = converter
    }

    func convert(_ buffer: AVAudioPCMBuffer) -> [Float] {
        let room = AVAudioFrameCount(Double(buffer.frameLength) * 16_000 / buffer.format.sampleRate) + 32
        guard let result = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: room) else { return [] }
        let feed = Feed(buffer)
        converter.convert(to: result, error: nil) { _, status in
            let next = feed.take()
            status.pointee = next == nil ? .noDataNow : .haveData
            return next
        }
        guard let samples = result.floatChannelData?[0] else { return [] }
        return Array(UnsafeBufferPointer(start: samples, count: Int(result.frameLength)))
    }

    private final class Feed: @unchecked Sendable {
        private var buffer: AVAudioPCMBuffer?
        init(_ buffer: AVAudioPCMBuffer) { self.buffer = buffer }
        func take() -> AVAudioPCMBuffer? {
            defer { buffer = nil }
            return buffer
        }
    }
}
