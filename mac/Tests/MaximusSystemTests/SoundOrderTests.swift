@preconcurrency import AVFoundation
import Foundation
import Testing

@testable import MaximusSystem

/// The pieces of sound come from a thread of macOS, and the main thread gets each of them by itself.
@MainActor @Suite struct SoundOrderTests {
    /// A piece that holds nothing but its own number.
    private nonisolated static func piece(_ number: Int, _ format: AVAudioFormat) -> AVAudioPCMBuffer {
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 16)!
        buffer.frameLength = 16
        for n in 0..<16 { buffer.floatChannelData![0][n] = Float(number) }
        return buffer
    }

    /// They come one by one from one thread, in tasks of their own. Swift does not promise the order of such tasks, but nothing here could
    /// break it: neither a busy main thread, nor a thread that is more and less urgent in turn.
    @Test func thePiecesKeepTheirOrder() async throws {
        let format = try #require(AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16_000, channels: 1, interleaved: false))
        let converter = try #require(SampleConverter(from: format))
        let count = 4000
        let numbers: [Int] = await withCheckedContinuation { over in
            var got: [Int] = []
            let block = Microphone.tap(converter) { samples in
                got.append(Int(samples[0]))
                if got.count.isMultiple(of: 100) { usleep(2000) }  // the main thread is busy at times, so that many pieces wait
                if got.count == count { over.resume(returning: got) }
            }
            Thread.detachNewThread {
                for n in 0..<count {
                    pthread_set_qos_class_self_np(n.isMultiple(of: 3) ? QOS_CLASS_BACKGROUND : QOS_CLASS_USER_INTERACTIVE, 0)
                    block(Self.piece(n, format), AVAudioTime(hostTime: 1))
                }
            }
        }
        let late = zip(numbers, numbers.dropFirst()).count { $0 > $1 }
        #expect(late == 0, "\(late) pieces came before an older one")
    }
}
