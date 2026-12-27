import CoreMedia
import CoreVideo
import Foundation
import MaximusDemo
import MaximusKit
import ScreenCaptureKit
import Testing

@testable import MaximusSystem

/// Pictures made here, in memory. Nothing starts a capture or asks for the permission.
struct CaptureTests {
    private let hidden: Set<String> = ["com.example.bank"]
    private let bank: (pid_t, String?) = (20, "com.example.bank")

    /// A video that says "yes" is heard through the room like any voice, and never straight from the Mac.
    @MainActor @Test func theScreenComesWithoutTheSoundOfTheMac() {
        #expect(!ScreenCapture.settings(for: CGSize(width: 1440, height: 900)).capturesAudio)
    }

    /// The connection sees to it that a full one goes now and then.
    @Test func aStartAndOtherHiddenAppsWantAFullPictureAndNumbersNeverRestart() {
        var gate = PictureGate()
        gate.privacy = Privacy(leftOut: [1])
        let first = (0..<61).map { _ in gate.judge(running: [], hidden: [], own: 1) }
        #expect(first.first == .send(1, isFull: true) && first[1] == .send(2, isFull: false))
        #expect(first.filter { if case .send(_, true) = $0 { true } else { false } }.count == 1)
        gate.restart()
        #expect(gate.judge(running: [], hidden: [], own: 1) == .lookAgain, "nothing is left out until the system says so")
        gate.privacy = Privacy(leftOut: [1])
        #expect(gate.judge(running: [], hidden: [], own: 1) == .send(62, isFull: true))
        #expect(gate.judge(running: [], hidden: [], own: 1) == .send(63, isFull: false))
        gate.privacy = Privacy(leftOut: [1, 20])
        #expect(gate.judge(running: [bank], hidden: hidden, own: 1) == .send(64, isFull: true))
        #expect(gate.judge(running: [bank], hidden: hidden, own: 1) == .send(65, isFull: false))
    }

    @Test func aHiddenAppHoldsPicturesBackAndThenEndsCapture() {
        var gate = PictureGate()
        gate.privacy = Privacy(leftOut: [1])
        let held = (0..<PictureGate.patience).map { _ in gate.judge(running: [bank], hidden: hidden, own: 1) }
        #expect(held.dropLast().allSatisfy { $0 == .lookAgain } && held.last == .giveUp)
        gate.privacy = Privacy(leftOut: [1, 20])
        #expect(gate.judge(running: [bank], hidden: hidden, own: 1) == .send(1, isFull: true))
        gate.privacy = Privacy(leftOut: [1])
        #expect(gate.judge(running: [bank], hidden: hidden, own: 1) == .lookAgain, "the count begins again")
    }

    private func sample(_ status: SCFrameStatus?, changed: [CGRect] = [], pixels: Bool = true, at time: CMTime = .zero) throws -> CMSampleBuffer {
        var buffer: CVPixelBuffer?
        CVPixelBufferCreate(nil, 32, 16, kCVPixelFormatType_32BGRA, nil, &buffer)
        let image = try #require(buffer)
        var sample: CMSampleBuffer?
        var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: time, decodeTimeStamp: .invalid)
        if pixels {
            var format: CMVideoFormatDescription?
            CMVideoFormatDescriptionCreateForImageBuffer(allocator: nil, imageBuffer: image, formatDescriptionOut: &format)
            CMSampleBufferCreateReadyWithImageBuffer(
                allocator: nil, imageBuffer: image, formatDescription: try #require(format), sampleTiming: &timing,
                sampleBufferOut: &sample)
        } else {
            CMSampleBufferCreateReady(
                allocator: nil, dataBuffer: nil, formatDescription: nil, sampleCount: 1, sampleTimingEntryCount: 1,
                sampleTimingArray: &timing, sampleSizeEntryCount: 0, sampleSizeArray: nil, sampleBufferOut: &sample)
        }
        let made = try #require(sample)
        if let status, let list = CMSampleBufferGetSampleAttachmentsArray(made, createIfNecessary: true) as? [NSMutableDictionary] {
            list.first?[SCStreamFrameInfo.status.rawValue] = status.rawValue
            list.first?[SCStreamFrameInfo.dirtyRects.rawValue] = changed.map(\.dictionaryRepresentation)
        }
        return made
    }

    @MainActor private final class Seen {
        var pictures: [(width: Int, height: Int, changed: [CGRect], at: UInt64?)] = []
        var sketches = 0
        var problems: [String] = []
    }

    /// The time of a picture is compared with that of a step, so both must come from the same clock.
    @Test func theSystemsClockIsTheDevicesClock() throws {
        let before = SystemClock.now
        let buffer = try sample(.complete, at: CMClockGetTime(CMClockGetHostTimeClock()))
        let after = SystemClock.now
        let taken = try #require(Receiver.time(of: buffer))
        #expect(taken + 1 >= before && taken <= after)
    }

    @Test func aTimeThatCannotBeRightIsNone() throws {
        let now = CMClockGetTime(CMClockGetHostTimeClock()).seconds
        for seconds in [now + 60, now - 60, 0, -1, 1e300] {
            #expect(Receiver.time(of: try sample(.complete, at: CMTime(seconds: seconds, preferredTimescale: 1_000_000))) == nil)
        }
        for time in [CMTime.invalid, .indefinite, .positiveInfinity, .negativeInfinity] {
            #expect(Receiver.time(of: try sample(.complete, at: time)) == nil)
        }
    }

    /// Only the code tells them apart. The words are in the person's language.
    @Test func whoEndedThePicturesIsReadFromTheCode() {
        func kind(_ code: SCStreamError.Code) -> CaptureFailure.Kind {
            CaptureFailure("It ended", NSError(domain: SCStreamErrorDomain, code: code.rawValue)).kind
        }
        #expect(kind(.userStopped) == .ended)
        for code in [SCStreamError.Code.userDeclined, .missingEntitlements] { #expect(kind(code) == .lasting) }
        for code in [SCStreamError.Code.failedToStart, .internalError, .noCaptureSource, .noDisplayList, .failedApplicationConnectionInterrupted] {
            #expect(kind(code) == .passing)
        }
        // "The stream was stopped by the system", from macOS 15 on.
        #expect(CaptureFailure("It ended", NSError(domain: SCStreamErrorDomain, code: -3821)).kind == .passing)
        // The main display is not there for a moment.
        #expect(CaptureFailure("It ended", CocoaError(.featureUnsupported)).kind == .passing)
        // The same number from somebody else means something else.
        #expect(CaptureFailure("It ended", NSError(domain: "example", code: SCStreamError.Code.userStopped.rawValue)).kind == .passing)
    }

    /// Nothing is captured: the picture is made here, and there is no stream to refresh.
    @MainActor @Test func aPictureThatIsHeldBackIsReported() throws {
        let capture = ScreenCapture { [] }
        var (given, missing) = (0, 0)
        capture.onFrame = { _ in given += 1 }
        capture.onMissing = { missing += 1 }
        capture.received(try #require(FakeScreen.picture(shade: 0.5)), [], 5, 0)
        #expect(given == 0 && missing == 1, "nothing is left out yet, so not even the first may go")
        capture.received(try #require(FakeScreen.picture(shade: 0.5)), [], 5, 7)
        #expect(missing == 1, "from another stream")
    }

    @MainActor @Test func aPictureThatCannotBeMadeIsReported() async throws {
        let seen = Seen()
        let receiver = Receiver { _, _, _, _ in } failed: { seen.problems.append($0.reason) } missed: { seen.problems.append("missed") }
        receiver.receive(try sample(.idle, pixels: false))
        receiver.receive(try sample(.complete, pixels: false))
        receiver.stopped(CocoaError(.featureUnsupported))
        for _ in 0..<100 where seen.problems.count < 2 { try await Task.sleep(for: .milliseconds(10)) }
        #expect(seen.problems.filter { $0 == "missed" }.count == 1)
    }

    @MainActor @Test func onlyCompletePicturesArePassedOn() async throws {
        let seen = Seen()
        let receiver = Receiver {
            seen.pictures.append(($0.width, $0.height, $1, $2))
            seen.sketches += $3 == nil ? 0 : 1
        } failed: { seen.problems.append($0.reason) }
        let area = CGRect(x: 2, y: 3, width: 10, height: 5)
        receiver.receive(try sample(.idle))
        receiver.receive(try sample(nil))
        receiver.receive(try sample(.complete, pixels: false))
        receiver.receive(try sample(.complete, changed: [area]))
        receiver.stopped(CocoaError(.featureUnsupported))
        for _ in 0..<500 where seen.pictures.isEmpty || seen.problems.isEmpty { try await Task.sleep(for: .milliseconds(10)) }
        #expect(seen.pictures.count == 1 && seen.problems.count == 1)
        let picture = try #require(seen.pictures.first)
        #expect(picture.width == 32 && picture.height == 16 && picture.changed == [area])
        #expect(seen.sketches == 1, "made here, and not on the main thread")
    }
}
