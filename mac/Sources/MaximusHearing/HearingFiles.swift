import CryptoKit
import Foundation

/// The program and the speech model on this Mac: NVIDIA's NeMo-Speech.cpp 0.4.0 and Nemotron for English. Their makers' pages
/// and the checksums of the downloads are in `server/voice-on-mac/files.sh`, which gets them.
struct HearingFiles: Sendable {
    static let usual = FileManager.default.homeDirectoryForCurrentUser.appending(path: ".local/share/maximus/voice")

    let folder: URL
    var release: URL { folder.appending(path: "nemo-speech-0.4.0-macos-aarch64-metal") }
    var model: URL { folder.appending(path: "nemotron-speech-streaming-en-0.6b.q8_0.gguf") }

    /// Of everything that is loaded as code, as `digest(ofCodeIn:)` makes it from the published download.
    static let code = "e3b08364ce6601aa9e08b672b17eb96d9157278462d7c4836f34dee167e71437"
    static let modelSum = "d9a01898d2a611c8764e23a1c2f45e70bbd5a425dc4de93692ac951dd603812d"

    /// It writes after each 160 ms of sound. Warming up would take 11 s and make the first words no faster.
    func command(port: UInt16) -> [String] {
        [release.appending(path: "bin/nemo-speech").path, "serve", "--host", "127.0.0.1", "--port", String(port), "--no-ui"]
            + ["--threads", "8", "--device", "metal", "--asr-model", model.path, "--asr.streaming.rnnt_right_context", "1"]
            + ["--asr.batching.enabled=false", "--no-warmup"]
    }

    /// Any program of this person can write into the folder, so the files are compared before each start. Nil if they are not the
    /// published ones. Otherwise this can tell later whether the program that was started runs with them. Throws if one is there but
    /// cannot be read, which says nothing about what is in it.
    func compared() throws -> Helper.Look? {
        do {
            let known = KnownFiles(try Self.code(in: release) + [model], needed: [release.appending(path: "bin/nemo-speech"), model])
            guard try Self.digest(ofCodeIn: release) == Self.code, try Self.digest(of: model) == Self.modelSum else { return nil }
            return { pid in known.areAll(of: pid) }
        } catch where Self.isGone(error) { return nil }
    }

    /// Foundation wraps what the system said, sometimes more than once.
    static func isGone(_ error: any Error) -> Bool {
        let all = sequence(first: error as NSError) { $0.userInfo[NSUnderlyingErrorKey] as? NSError }
        return all.contains { error in
            switch error.domain {
            case NSCocoaErrorDomain: [NSFileNoSuchFileError, NSFileReadNoSuchFileError].contains(error.code)
            case NSPOSIXErrorDomain: [Int(ENOENT), Int(ENOTDIR)].contains(error.code)
            default: false
            }
        }
    }

    private static func code(in release: URL) throws -> [URL] {
        try ["bin", "lib"].flatMap { part in
            let folder = release.appending(path: part)
            return try FileManager.default.subpathsOfDirectory(atPath: folder.path).map { folder.appending(path: $0) }
        }
    }

    static func digest(ofCodeIn release: URL) throws -> String { try digest(of: ["bin", "lib"], in: release) }

    /// Of the names and all that is in these folders.
    static func digest(of parts: [String], in folder: URL) throws -> String {
        var all = SHA256()
        for part in parts {
            let files = FileManager.default
            for name in try files.subpathsOfDirectory(atPath: folder.appending(path: part).path).sorted() {
                let file = folder.appending(path: "\(part)/\(name)")
                let kind = try files.attributesOfItem(atPath: file.path)[.type] as? FileAttributeType
                if kind == .typeDirectory { continue }
                let holds = kind == .typeSymbolicLink ? "-> " + (try files.destinationOfSymbolicLink(atPath: file.path)) : try digest(of: file)
                all.update(data: Data("\(part)/\(name) \(holds)\n".utf8))
            }
        }
        return hex(all.finalize())
    }

    static func digest(of file: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: file)
        defer { try? handle.close() }
        var hash = SHA256()
        while try autoreleasepool(invoking: {
            guard let piece = try handle.read(upToCount: 4 << 20), !piece.isEmpty else { return false }
            hash.update(data: piece)
            return true
        }) {}
        return hex(hash.finalize())
    }

    private static func hex(_ digest: SHA256.Digest) -> String { digest.map { String(format: "%02x", $0) }.joined() }
}
