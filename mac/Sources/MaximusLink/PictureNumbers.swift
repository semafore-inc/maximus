/// The app counts every picture that it takes. The server counts those that leave, and goes on counting over the next
/// connection.
struct PictureNumbers {
    /// The app's number of each picture that was handed over. The first one is the server's `before + 1`.
    private var sent: [Int] = []
    /// The server's number of the last picture before those: from an earlier connection, or forgotten since.
    private var before: Int
    /// Nobody asks about older ones.
    static let kept = 1024

    /// - Parameter last: the number of the last picture that left over any connection before.
    init(after last: Int = 0) { before = last }

    /// The server's number of the last picture that was handed over.
    var last: Int { before + sent.count }

    mutating func add(_ number: Int) {
        sent.append(number)
        guard sent.count > 2 * Self.kept else { return }
        before += sent.count - Self.kept
        sent = Array(sent.suffix(Self.kept))
    }

    /// Those after this number were taken back before they left. The next picture gets their number.
    mutating func takeBack(after last: Int) { sent = Array(sent.prefix(max(0, last - before))) }

    /// 0, which the core takes for too old, if the server never got such a picture over this connection.
    func own(for server: Int) -> Int {
        // Compared first: a server can write any number, and the smallest ones cannot be made smaller.
        guard server > before, server <= last else { return 0 }
        return sent[server - before - 1]
    }

    /// The server's number of exactly this picture, if it was handed over on this connection. The last one, if it went twice.
    func exact(for own: Int) -> Int? { sent.lastIndex(of: own).map { before + $0 + 1 } }

    /// The newest that the server had when the app was at this number. If that was over an earlier connection, the last one
    /// from there, so that none of those can pass for a newer one.
    func server(for own: Int) -> Int { before + (sent.lastIndex { $0 <= own }.map { $0 + 1 } ?? 0) }
}
