import Foundation
import Observation

/// A line that was just saved, until the person takes it back or puts it away.
public struct Remembered: Sendable, Equatable, Identifiable {
    public let id: String
    public let line: String
    /// When it was saved.
    let since: UInt64
    public var words: String { "Remembered: \(line)" }
}

/// Where the lines are written. Tests hand in one that fails.
public protocol MemoryFiling: Sendable {
    /// Nothing if there is no file yet.
    func read() throws -> Data?
    func write(_ data: Data) throws
}

/// What the person asked Maximus to remember for good. It is in one file on this Mac, and nowhere else.
///
/// The core decides what may get in. Here it is only written down, shown and taken out again.
@MainActor @Observable public final class Memory {
    /// The oldest first.
    public private(set) var lines: [String]
    /// While it is off, nothing is added and the server gets no line. The lines stay in the file.
    public private(set) var isOn: Bool
    /// What went wrong with the file, for the person.
    public private(set) var problem: String?
    /// Which line the core meant by a name. It gives each name once, so this is only about the time since the app started.
    @ObservationIgnored private var named: [String: String] = [:]
    /// There is a file that this version cannot read. It is not written over before the person says so.
    @ObservationIgnored private var isUnreadable = false
    @ObservationIgnored private let file: any MemoryFiling

    static let cannotRead = "Your memory file cannot be read, so nothing is added to it. “Delete all” starts a new one."
    static let cannotWrite = "Your memory file cannot be written, so nothing was changed."

    public init(_ file: any MemoryFiling) {
        self.file = file
        do {
            let known = try file.read().map { try JSONDecoder().decode(Content.self, from: $0) } ?? Content()
            guard known.version == Content.current else { throw CocoaError(.fileReadCorruptFile) }
            (lines, isOn) = (known.lines, known.on)
        } catch {
            (lines, isOn, isUnreadable, problem) = ([], true, true, Self.cannotRead)
        }
    }

    /// For the core. Nothing while it is off.
    public var facts: JSONValue { isOn ? .array(lines.map(JSONValue.string)) : .null }

    /// Another core gives its names anew.
    func forgetNames() { named = [:] }

    /// Whether the line is in the file now.
    public func add(_ line: String, as name: String) -> Bool {
        guard isOn, !isUnreadable else { return false }
        guard lines.contains(line) || write(lines + [line], on: true) else { return false }
        named[name] = line
        return true
    }

    /// Takes out the line that the core meant by this name. True if it is not in the file any more.
    public func undo(_ name: String) -> Bool {
        guard let line = named[name] else { return true }
        return remove(line) != nil
    }

    /// The names that the core has for the line. Nothing if it could not be taken out.
    public func remove(_ line: String) -> [String]? {
        guard write(lines.filter { $0 != line }, on: isOn) else { return nil }
        return forget { $0 == line }
    }

    /// Also puts an empty file in the place of one that cannot be read. The names are those of `remove`.
    public func removeAll() -> [String]? {
        guard write([], on: isOn, over: true) else { return nil }
        isUnreadable = false
        return forget { _ in true }
    }

    public func turn(on: Bool) {
        guard on != isOn else { return }
        _ = write(lines, on: on)
    }

    private func forget(_ isGone: (String) -> Bool) -> [String] {
        let gone = named.filter { isGone($0.value) }.keys.sorted()
        named = named.filter { !isGone($0.value) }
        return gone
    }

    /// Nothing changes here that is not in the file.
    private func write(_ next: [String], on: Bool, over: Bool = false) -> Bool {
        guard !isUnreadable || over else { return false }
        do {
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
            try file.write(encoder.encode(Content(on: on, lines: next)))
        } catch {
            problem = Self.cannotWrite
            return false
        }
        (lines, isOn, problem) = (next, on, nil)
        return true
    }

    private struct Content: Codable {
        static let current = 1
        var version = current
        var on = true
        var lines: [String] = []
    }
}

/// A file that only the person can read, in a folder that only they can open.
public struct MemoryFile: MemoryFiling {
    /// Fifty lines are far smaller. Nothing larger is read, whatever somebody put there.
    static let mostBytes = 1_000_000
    private let folder: URL
    private var url: URL { folder.appending(path: "memory.json") }

    public init(folder: URL = .applicationSupportDirectory.appending(path: "Maximus/Memory")) {
        self.folder = folder
    }

    public func read() throws -> Data? {
        do {
            let handle = try FileHandle(forReadingFrom: url)
            defer { try? handle.close() }
            let data = try handle.read(upToCount: Self.mostBytes + 1) ?? Data()
            guard data.count <= Self.mostBytes else { throw CocoaError(.fileReadTooLarge) }
            return data
        } catch CocoaError.fileReadNoSuchFile, CocoaError.fileNoSuchFile {
            return nil
        }
    }

    /// All of it or nothing: a new file takes the place of the old one only when it is whole.
    public func write(_ data: Data) throws {
        let files = FileManager.default
        try files.createDirectory(at: folder, withIntermediateDirectories: true)
        try files.setAttributes([.posixPermissions: 0o700], ofItemAtPath: folder.path)
        let new = folder.appending(path: "memory.new")
        try? files.removeItem(at: new)
        let descriptor = open(new.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
        guard descriptor >= 0 else { throw CocoaError(.fileWriteUnknown) }
        let handle = FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
        do {
            try handle.write(contentsOf: data)
            try handle.synchronize()
            try handle.close()
            guard rename(new.path, url.path) == 0 else { throw CocoaError(.fileWriteUnknown) }
        } catch {
            try? files.removeItem(at: new)
            throw error
        }
    }
}
