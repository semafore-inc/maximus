/// The app counts every picture that it takes. The server counts those that it gets, and starts again with each connection.
struct PictureNumbers {
    /// The app's number of each picture that was handed over. The first one is the server's 1.
    private var sent: [Int] = []
    /// How many were forgotten at the front.
    private var before = 0
    /// Nobody asks about older ones.
    static let kept = 1024

    var count: Int { before + sent.count }

    mutating func add(_ number: Int) {
        sent.append(number)
        guard sent.count > 2 * Self.kept else { return }
        before += sent.count - Self.kept
        sent = Array(sent.suffix(Self.kept))
    }

    /// 0, which the core takes for too old, if the server never got such a picture.
    func own(for server: Int) -> Int {
        // Compared first: a server can write any number, and the smallest ones cannot be made smaller.
        guard server > before, server <= count else { return 0 }
        return sent[server - before - 1]
    }

    /// The newest that the server had when the app was at this number. 0 if it had none.
    func server(for own: Int) -> Int { before + (sent.lastIndex { $0 <= own }.map { $0 + 1 } ?? 0) }
}
