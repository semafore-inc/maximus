import Foundation
import MaximusKit

/// What the server takes. It says so when a connection opens.
public struct WireLimits: Sendable, Equatable {
    public var picturesPerSecond: Int
    /// The largest encoded picture, in bytes.
    public var pictureBytes: Int
    public init(picturesPerSecond: Int, pictureBytes: Int) {
        self.picturesPerSecond = max(1, picturesPerSecond)
        self.pictureBytes = pictureBytes
    }
}

public enum WireEvent: Sendable, Equatable {
    case opened(WireLimits)
    /// An app event of the server.
    case message(topic: String, JSONValue)
    case speech(SpeechState, text: String)
    /// The connection is gone. Another one may work.
    case lost(String)
    /// The app's own side ended it, so what was handed over last may not have left. Another one may work.
    case ended(String)
    /// Trying again would not help: the person has to change something first.
    case refused(String)

    /// The app events that mean something to the app. The contract asks to ignore all others.
    public static let topics: Set<String> = ["maximus.ready", "maximus.task", "maximus.say", "maximus.action"]
}

public enum WireError: Error, Sendable, Equatable {
    /// One message is larger than the server takes.
    case tooLarge
    /// Too much waits already.
    case full
    case closed
}

/// One connection to a server, from its opening to its end. It is never opened twice, so nothing that waited in it can
/// go out over the next one.
@MainActor public protocol Wire: AnyObject {
    var onEvent: ((WireEvent) -> Void)? { get set }
    /// - Parameter last: the number of the last picture that left over any connection before, so that no number ever stands
    ///   for two pictures.
    func open(picturesAfter last: Int)
    /// Ends it at once. What has not left yet is dropped, and no event follows.
    func close()
    func send(track: String, _ message: JSONValue) throws(WireError)
    /// - Parameter ms: when it was taken, on the device's clock.
    func send(picture: Data, takenAt ms: UInt64) throws(WireError)
    /// 16 kHz mono samples, from -1 to 1.
    func send(sound: [Float]) throws(WireError)
    /// The number of the last picture that left, whether or not it arrived. It stays known after the end.
    var lastPicture: Int { get }
    /// Takes back a picture that only waits. It never gets a number.
    ///
    /// - Returns: whether one is on its way. That one cannot be taken back, and may still arrive.
    func takeBackPicture() -> Bool
    /// The same for sound.
    func takeBackSound() -> Bool
    /// The last picture was handed over, and has not been written to the network to its end.
    var hasPicture: Bool { get }
    /// The same for sound, but only roughly: the client library counts a piece as sent when it begins to write it.
    var hasSound: Bool { get }
}
