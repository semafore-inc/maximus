import Foundation

/// A speech model that hears a whole sentence at once, after its end, over `POST /v1/audio/transcriptions`. Both NeMo-Speech.cpp and
/// llama.cpp have that address. `server/src/maximus_server/recognisers/again.py` does the same.
@MainActor final class Again {
    /// What went wrong. It never repeats a word of what was said.
    enum Failure: Error, Equatable, CustomStringConvertible {
        case notReady, unreachable, notOurs, tooMuch, noText
        case refused(status: Int)

        var description: String {
            switch self {
            case .notReady: "it is not ready"
            case .unreachable: "it could not be reached"
            case .notOurs: "another program answers in its place"
            case .tooMuch: "it sent far too much"
            case .noText: "it sent something that is no text"
            case .refused(let status): "it refused, with status \(status)"
            }
        }
    }

    /// What one kind of program wants to know next to the sound. Each serves one model, so nobody names it: NeMo-Speech.cpp answers 404
    /// to a name that it does not know.
    enum Kind: Sendable {
        case nemo
        /// Without the language, some models translate or guess.
        case llama

        var fields: [(name: String, value: String)] {
            switch self {
            case .nemo: [("response_format", "json")]
            case .llama: [("response_format", "json"), ("language", "en"), ("temperature", "0")]
            }
        }
    }

    private let kind: Kind
    private let helper: Helper
    /// The live words come from the same program, so it is not started again only because this is slow.
    private let isShared: Bool

    init(_ kind: Kind, in helper: Helper, isShared: Bool) { (self.kind, self.helper, self.isShared) = (kind, helper, isShared) }

    var isReady: Bool { helper.door != nil }

    /// - Parameter sound: 16 kHz mono, 16 bits a sample.
    func text(of sound: Data) async throws(Failure) -> String {
        guard let door = helper.door else { throw .notReady }
        let mark = "maximus-\(UUID().uuidString)"
        let question = Question(
            door, path: "/v1/audio/transcriptions", kind: "multipart/form-data; boundary=\(mark)", body: form(sound, mark),
            isOurs: { [helper] in await helper.holdsSoon(door, from: $0) })
        let (status, body) = try await question.ask()
        guard status == 200 else { throw .refused(status: status) }
        guard let answer = try? JSONSerialization.jsonObject(with: body) as? [String: Any], let text = answer["text"] as? String else { throw .noText }
        if !isShared { helper.judge(door, isStuck: false) }
        return text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }

    /// Nobody waited for its answer any longer. If that happens again and again, it is started anew.
    func wasLate() {
        if !isShared, let door = helper.door { helper.judge(door, isStuck: true) }
    }

    private func form(_ sound: Data, _ mark: String) -> Data {
        var all = Data()
        for (name, value) in kind.fields { all += Data("--\(mark)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n".utf8) }
        all += Data("--\(mark)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\nContent-Type: audio/wav\r\n\r\n".utf8)
        return all + Self.wav(sound) + Data("\r\n--\(mark)--\r\n".utf8)
    }

    static func wav(_ sound: Data) -> Data {
        func number<Number: FixedWidthInteger>(_ number: Number) -> Data { withUnsafeBytes(of: number.littleEndian) { Data($0) } }
        let (size, rate) = (UInt32(sound.count), UInt32(16_000))
        let format = number(UInt32(16)) + number(UInt16(1)) + number(UInt16(1)) + number(rate) + number(rate * 2) + number(UInt16(2)) + number(UInt16(16))
        return Data("RIFF".utf8) + number(size + 36) + Data("WAVEfmt ".utf8) + format + Data("data".utf8) + number(size) + sound
    }
}
