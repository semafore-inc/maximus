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
    func open()
    /// Ends it at once. What has not left yet is dropped, and no event follows.
    func close()
    func send(track: String, _ message: JSONValue) throws(WireError)
    /// - Parameter ms: when it was taken, on the device's clock.
    func send(picture: Data, takenAt ms: UInt64) throws(WireError)
    /// 16 kHz mono samples, from -1 to 1.
    func send(sound: [Float]) throws(WireError)
    /// The last picture was handed over, and has not been written to the network to its end.
    var hasPicture: Bool { get }
    /// The same for sound, but only roughly: the client library counts a piece as sent when it begins to write it.
    var hasSound: Bool { get }
}
