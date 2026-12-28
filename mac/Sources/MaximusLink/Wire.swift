import Foundation
import MaximusKit

/// What the server takes. It says so when a connection opens.
public struct WireLimits: Sendable, Equatable {
    public var picturesPerSecond: Int
    /// The largest encoded picture, in bytes.
    public var pictureBytes: Int
    /// Whether it takes only what changed since the last picture.
    public var takesAreas: Bool
    public init(picturesPerSecond: Int, pictureBytes: Int, takesAreas: Bool = false) {
        self.picturesPerSecond = max(1, picturesPerSecond)
        self.pictureBytes = pictureBytes
        self.takesAreas = takesAreas
    }
}

/// A rectangle of a picture that changed, in pixels from the top left corner, with an encoded image of just that.
public struct PictureArea: Sendable, Equatable {
    public let x: Int, y: Int, width: Int, height: Int
    public let data: Data
    public init(x: Int, y: Int, width: Int, height: Int, data: Data) {
        (self.x, self.y, self.width, self.height) = (x, y, width, height)
        self.data = data
    }
}

/// A picture in the form in which it leaves. Each one gets a number of its own, also if it says that nothing changed.
public enum WirePicture: Sendable, Equatable {
    /// A full one. No areas can build on it.
    case still(Data)
    /// A full one, on which areas can build.
    case whole(Data, PictureSize)
    /// What changed since the picture before. The server lays it over that one.
    case areas([PictureArea])
}

public enum WireEvent: Sendable, Equatable {
    /// Nobody has answered yet, because the server is starting. The same attempt goes on.
    case starting
    case opened(WireLimits)
    /// An app event of the server.
    case message(topic: String, JSONValue)
    case speech(SpeechState, text: String, sentence: UInt64? = nil)
    /// Nothing more comes for this sentence. `isCut`: its end was not understood.
    case sentenceOver(UInt64, isCut: Bool)
    /// The server cannot use the areas that it has. Areas that only waited are dropped, and have no number.
    case needsWhole
    /// The connection is gone. Another one may work.
    case lost(String)
    /// The app's own side ended it, so what was handed over last may not have left. Another one may work.
    case ended(String)
    /// The server ended it as planned. The next one can be made at once.
    case moved
    /// There is no place yet. Another one will work later, and the server may say when to ask again, in seconds.
    case waiting(ServerWait, askAgain: Double?)
    /// Trying again would not help: the person has to change something first.
    case refused(String)

    /// The app events that mean something to the app. The contract asks to ignore all others.
    public static let topics: Set<String> = ["maximus.ready", "maximus.task", "maximus.say", "maximus.action", "maximus.seen", "maximus.voice", "maximus.look", "maximus.speed"]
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
    /// - Returns: false if nothing was sent, because a full picture has to come first. Never for a full one.
    func send(picture: WirePicture, takenAt ms: UInt64) throws(WireError) -> Bool
    /// Whether the next picture has to be a full one.
    var needsWhole: Bool { get }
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
