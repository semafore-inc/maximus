import AVFoundation
import Testing

@testable import MaximusSystem

struct SampleTests {
    /// A made-up tone, not a recording.
    @Test(arguments: [44_100.0, 48_000.0]) func anyFormatBecomesSixteenKilohertzMono(_ rate: Double) throws {
        let format = try #require(AVAudioFormat(standardFormatWithSampleRate: rate, channels: 2))
        let converter = try #require(SampleConverter(from: format))
        var total = 0
        for _ in 0..<10 {
            let buffer = try #require(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(rate / 10)))
            buffer.frameLength = buffer.frameCapacity
            for channel in 0..<2 {
                for index in 0..<Int(buffer.frameLength) {
                    buffer.floatChannelData?[channel][index] = Float(sin(Double(index) * 440 * 2 * .pi / rate)) * 0.5
                }
            }
            let samples = converter.convert(buffer)
            #expect(samples.allSatisfy { abs($0) <= 1 })
            total += samples.count
        }
        #expect(abs(total - 16_000) < 400)
    }
}
