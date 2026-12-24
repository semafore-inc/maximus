@preconcurrency import AVFoundation
import Foundation
import MaximusKit

/// The real microphone, as 16 kHz mono samples.
@MainActor public final class Microphone: MicrophoneCapturing {
    public var onSamples: (([Float]) -> Void)?
    public var onFailure: ((String) -> Void)?
    private var engine: AVAudioEngine?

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
        engine.inputNode.installTap(onBus: 0, bufferSize: 2048, format: format) { [weak self] buffer, _ in
            let samples = converter.convert(buffer)
            guard !samples.isEmpty else { return }
            Task { @MainActor in
                // A block may arrive just after the person muted.
                if self?.engine != nil { self?.onSamples?(samples) }
            }
        }
        do {
            try engine.start()
            self.engine = engine
        } catch {
            engine.inputNode.removeTap(onBus: 0)
            onFailure?("The microphone did not start: \(error.localizedDescription)")
        }
    }

    public func stop() {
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
