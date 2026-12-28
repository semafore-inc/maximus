import Foundation

/// Cohere Transcribe 2.0 Nano for llama.cpp, b13742: a model that hears whole sentences. The app does not load it. It uses it if its
/// files are there, where `server/voice-on-mac/get.sh nano` puts them. Names and checksums are those of
/// `server/voice-on-mac/more-files.sh`.
struct NanoFiles: Sendable {
    struct File: Sendable {
        let name: String
        let sum: String
    }

    let folder: URL
    var release = "llama-b13742"
    var archive = File(name: "llama-b13742-bin-macos-arm64.tar.gz", sum: "afc6dce7304007d95bc34ade09f843f3831ae0c4e4624cec452fda6aa17bf4c1")
    var words = File(name: "cohere-transcribe-2.0-nano-Q8_0.gguf", sum: "f74c2d3aad7fd4d21a35d4f073c52f773174f23f08e45714310defbc5ca711b7")
    var ears = File(name: "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf", sum: "8d63b09ac86cea21f190e35a3e7dabd0a1357499590fa9c7984c6e72c51ef90c")

    /// Nil if something is missing. `compare` looks whether it is what was published.
    var model: SecondModel? {
        guard let program, [archive, words, ears].allSatisfy({ FileManager.default.fileExists(atPath: place($0).path) }) else { return nil }
        return SecondModel(
            name: "Cohere Transcribe 2.0 Nano", kind: .llama, keyName: "LLAMA_API_KEY", command: { command(program, port: $0) },
            compare: { try compared(program) })
    }

    private func place(_ file: File) -> URL { folder.appending(path: file.name) }

    private var unpacked: URL { folder.appending(path: release) }

    /// Where the makers put it differs from one release to the next.
    private var program: URL? {
        let all = (try? FileManager.default.subpathsOfDirectory(atPath: unpacked.path)) ?? []
        return all.sorted().first { $0.split(separator: "/").last == "llama-server" }.map { unpacked.appending(path: $0) }
    }

    /// One person speaks at a time. Nothing of a sentence is kept for the next one, and nothing is written about it.
    private func command(_ program: URL, port: UInt16) -> [String] {
        [program.path, "--host", "127.0.0.1", "--port", String(port), "--offline", "--no-ui", "--no-slots"]
            + ["-m", place(words).path, "--mmproj", place(ears).path, "-ngl", "99", "-c", "4096", "-np", "1"]
            + ["--cache-ram", "0", "--no-cache-prompt", "-lv", "1"]
    }

    /// As `HearingFiles.compared`. The makers publish a checksum of the archive only, so what was unpacked is compared with what is in
    /// the archive. The program does not keep the models open, so only their marks tell whether they were changed since.
    private func compared(_ program: URL) throws -> Helper.Look? {
        do {
            let all = try FileManager.default.subpathsOfDirectory(atPath: unpacked.path).map { unpacked.appending(path: $0) }
            let known = KnownFiles(all + [place(words), place(ears)], needed: [program])
            for file in [archive, words, ears] { guard try HearingFiles.digest(of: place(file)) == file.sum else { return nil } }
            guard try isFromArchive() else { return nil }
            return { pid in known.areAll(of: pid) }
        } catch where HearingFiles.isGone(error) { return nil }
    }

    private func isFromArchive() throws -> Bool {
        let files = FileManager.default
        let fresh = files.temporaryDirectory.appending(path: "maximus-\(UUID().uuidString)")
        try files.createDirectory(at: fresh, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? files.removeItem(at: fresh) }
        guard try Tool.succeeds("/usr/bin/tar", ["-xf", place(archive).path, "-C", fresh.path], within: .seconds(60)) else { return false }
        // Some archives have a folder around everything.
        let inside = fresh.appending(path: release)
        let source = files.fileExists(atPath: inside.path) ? inside : fresh
        return try HearingFiles.digest(of: ["."], in: source) == HearingFiles.digest(of: ["."], in: unpacked)
    }
}
