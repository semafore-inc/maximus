import Darwin
import Foundation

/// Files that were compared with their checksums, and whether a program runs with exactly these. Reads none of them again.
struct KnownFiles: Sendable {
    enum Answer: Sendable {
        /// Something is not what was compared, or not certainly.
        case no
        /// It has not loaded all that it needs.
        case notYet
        case yes
    }

    private struct Place: Hashable {
        let volume: UInt32
        let number: UInt64
    }

    /// No program can set the time of the last change by itself, so a file that was changed and changed back has another one.
    private struct Mark: Equatable {
        let place: Place
        let size: off_t
        let seconds: Int
        let nanoseconds: Int

        init?(_ file: URL) {
            var found = stat()
            guard lstat(file.path, &found) == 0 else { return nil }
            place = Place(volume: UInt32(bitPattern: found.st_dev), number: found.st_ino)
            (size, seconds, nanoseconds) = (found.st_size, found.st_ctimespec.tv_sec, found.st_ctimespec.tv_nsec)
        }
    }

    private let files: [URL]
    private let marks: [Mark?]
    private let needed: Set<Place>

    /// To be made before the files are compared.
    /// - Parameter needed: those that the program always loads.
    init(_ files: [URL], needed: [URL]) {
        self.files = files
        marks = files.map(Mark.init)
        self.needed = Set(needed.compactMap { Mark($0)?.place })
    }

    func areAll(of pid: pid_t) -> Answer {
        let loaded = Self.loaded(by: pid)
        guard marks == files.map(Mark.init), !marks.contains(nil) else { return .no }
        let known = Set(marks.compactMap { $0?.place })
        // What belongs to root comes with macOS, or somebody with its password has allowed it.
        guard loaded.allSatisfy({ !$0.isCode || $0.isOfRoot || known.contains($0.place) }) else { return .no }
        return needed.isSubset(of: loaded.map(\.place)) ? .yes : .notYet
    }

    private static func loaded(by pid: pid_t) -> [(place: Place, isCode: Bool, isOfRoot: Bool)] {
        var all: [(Place, Bool, Bool)] = []
        var address: UInt64 = 0
        var region = proc_regionwithpathinfo()
        let size = Int32(MemoryLayout<proc_regionwithpathinfo>.size)
        while proc_pidinfo(pid, PROC_PIDREGIONPATHINFO, address, &region, size) == size {
            let file = region.prp_vip.vip_vi.vi_stat
            if file.vst_ino != 0 {
                let isCode = region.prp_prinfo.pri_protection & UInt32(VM_PROT_EXECUTE) != 0
                all.append((Place(volume: file.vst_dev, number: file.vst_ino), isCode, file.vst_uid == 0))
            }
            let next = region.prp_prinfo.pri_address + region.prp_prinfo.pri_size
            guard next > address else { break }
            address = next
        }
        return all
    }
}
