import MaximusKit
import MaximusLink

/// The app's own wire, which can be cut like a network that fails. Nothing else is changed on the way.
@MainActor final class CuttableWire: Wire {
    private let inner: any Wire
    private let onUse: (CuttableWire) -> Void

    var onEvent: ((WireEvent) -> Void)? {
        get { inner.onEvent }
        set { inner.onEvent = newValue }
    }

    init(_ inner: any Wire, onUse: @escaping (CuttableWire) -> Void) { (self.inner, self.onUse) = (inner, onUse) }

    /// The connection ends here and now. The app hears of it as of any lost connection.
    func cut() {
        let tell = inner.onEvent
        inner.close()
        tell?(.lost("The connection was lost"))
    }

    func open(picturesAfter last: Int) {
        onUse(self)
        inner.open(picturesAfter: last)
    }
    func close() { inner.close() }
    func send(track: String, _ message: JSONValue) throws(WireError) { try inner.send(track: track, message) }
    func send(picture: WirePicture, takenAt ms: UInt64) throws(WireError) -> Bool { try inner.send(picture: picture, takenAt: ms) }
    func send(sound: [Float]) throws(WireError) { try inner.send(sound: sound) }
    var needsWhole: Bool { inner.needsWhole }
    var lastPicture: Int { inner.lastPicture }
    func takeBackPicture() -> Bool { inner.takeBackPicture() }
    func takeBackSound() -> Bool { inner.takeBackSound() }
    var hasPicture: Bool { inner.hasPicture }
    var hasSound: Bool { inner.hasSound }
}
