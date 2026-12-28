import Foundation

/// An answer of a program on this Mac, piece by piece as it comes in. It is small, so all of it is kept until it is whole.
struct HTTPAnswer {
    /// A minute of fast speech has about 1500 characters.
    static let largest = 16_384
    private static let gap = Data("\r\n\r\n".utf8), line = Data("\r\n".utf8)

    private var bytes = Data()

    /// Whether that is still little enough.
    mutating func take(_ data: Data) -> Bool {
        bytes += data
        return bytes.count <= Self.largest
    }

    /// Nil if there is more to come.
    /// - Parameter isOver: nothing more comes.
    func whole(isOver: Bool) -> (status: Int, body: Data)? {
        guard let head = bytes.range(of: Self.gap) else { return nil }
        let lines = String(decoding: bytes[..<head.lowerBound], as: UTF8.self).components(separatedBy: "\r\n")
        let first = lines[0].split(separator: " ")
        guard first.count > 1, first[0].hasPrefix("HTTP/1."), let status = Int(first[1]) else { return nil }
        let fields = Dictionary(
            lines.dropFirst().compactMap { line in
                line.firstIndex(of: ":").map { (line[..<$0].lowercased(), line[line.index(after: $0)...].trimmingCharacters(in: .whitespaces)) }
            }, uniquingKeysWith: { $1 })
        let rest = Data(bytes[head.upperBound...])
        if fields["transfer-encoding"]?.lowercased() == "chunked" { return Self.joined(rest).map { (status, $0) } }
        if let size = fields["content-length"].flatMap(Int.init), size >= 0 { return rest.count >= size ? (status, rest.prefix(size)) : nil }
        return isOver ? (status, rest) : nil
    }

    /// The pieces, each of which comes after its length. Nil without the last one, which is empty.
    private static func joined(_ pieces: Data) -> Data? {
        var (all, rest) = (Data(), pieces[...])
        while let end = rest.range(of: line) {
            let length = String(decoding: rest[..<end.lowerBound], as: UTF8.self).prefix { $0 != ";" }
            guard let size = Int(length, radix: 16), size >= 0, size <= largest else { return nil }
            if size == 0 { return all }
            guard rest[end.upperBound...].count >= size + line.count else { return nil }
            all += rest[end.upperBound..<(end.upperBound + size)]
            rest = rest[(end.upperBound + size + line.count)...]
        }
        return nil
    }
}
