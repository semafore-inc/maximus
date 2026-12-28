import Darwin
import Foundation

/// A program that ends with this one, however this one ends, and that has none of its permissions.
package final class ChildProgram: Sendable {
    /// Its input is ours. That closes even if we crash. Then the shell ends the program, and everything the program has started.
    ///
    /// Secrets come first over that input, and the program reads them as its own first lines. So they stand in no list of programs and in
    /// no environment.
    private static let leash = """
        exec 3<&0 </dev/null
        lines=$1
        shift
        secrets=
        if [ "$lines" -gt 0 ]; then
            while [ "$lines" -gt 0 ]; do
                IFS= read -r line <&3
                secrets="$secrets$line
        "
                lines=$((lines - 1))
            done
            printf '%s' "$secrets" | "$@" 3<&- &
            program=$!
            unset secrets line
        else
            "$@" 3<&- &
            program=$!
        fi
        (while read -r _; do :; done <&3; kill "$program"; sleep 2; kill -9 -$$) &
        exec 3<&-
        wait "$program"
        kill -9 -$$
        """

    /// The shell, which leads a session and a group of its own.
    package let pid: pid_t
    /// Ends when the program has ended, and nothing of it is left.
    package let end: Task<Void, Never>
    private let input: FileHandle

    /// - Parameters:
    ///   - secrets: the lines for the program's input, each without a line break in it.
    ///   - log: a file that gets everything the program says. It has to exist. Without one, nobody hears it.
    package init?(_ command: [String], environment: [String: String], secrets: [String] = [], log: URL? = nil) {
        guard !secrets.contains(where: { $0.contains(where: \.isNewline) }) else { return nil }
        var ends: [Int32] = [0, 0]
        guard pipe(&ends) == 0 else { return nil }
        _ = fcntl(ends[1], F_SETFD, FD_CLOEXEC)  // a copy in another child would keep it open
        _ = fcntl(ends[1], F_SETNOSIGPIPE, 1)  // or a shell that is gone already would end us, too
        defer { Darwin.close(ends[0]) }
        input = FileHandle(fileDescriptor: ends[1], closeOnDealloc: true)
        guard let pid = Self.spawn(["/bin/sh", "-c", Self.leash, "sh", String(secrets.count)] + command, environment, input: ends[0], log: log)
        else { return nil }
        self.pid = pid
        // Short enough for the pipe, so this never waits.
        if !secrets.isEmpty { try? input.write(contentsOf: Data(secrets.map { $0 + "\n" }.joined().utf8)) }
        end = Task.detached {
            await withCheckedContinuation { over in
                DispatchQueue.global().async {
                    var how = siginfo_t()
                    while waitid(P_PID, id_t(pid), &how, WEXITED | WNOWAIT) != 0, errno == EINTR {}
                    killpg(pid, SIGKILL)  // before its number can belong to somebody else
                    while waitpid(pid, nil, 0) < 0, errno == EINTR {}
                    over.resume()
                }
            }
        }
    }

    package func close() { try? input.close() }

    private static func spawn(_ command: [String], _ environment: [String: String], input: Int32, log: URL?) -> pid_t? {
        var actions: posix_spawn_file_actions_t?
        var attributes: posix_spawnattr_t?
        posix_spawn_file_actions_init(&actions)
        posix_spawnattr_init(&attributes)
        defer {
            posix_spawn_file_actions_destroy(&actions)
            posix_spawnattr_destroy(&attributes)
        }
        posix_spawn_file_actions_adddup2(&actions, input, 0)
        for output in [Int32(1), 2] { posix_spawn_file_actions_addopen(&actions, output, log?.path ?? "/dev/null", O_WRONLY | O_APPEND, 0) }
        posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT))
        guard disclaim(&attributes) else { return nil }
        let words = command.map { strdup($0) } + [nil]
        let settings = environment.map { strdup("\($0)=\($1)") } + [nil]
        defer { (words + settings).forEach { free($0) } }
        var pid = pid_t()
        return posix_spawn(&pid, command[0], &actions, &attributes, words, settings) == 0 ? pid : nil
    }

    /// macOS otherwise lets a child use what the person has allowed Maximus: to see the screen, to click, to listen. The files of this
    /// one lie where other programs can change them, and it needs no permission. There is no public function to refuse it. If this
    /// one ever goes away, nothing is started.
    private static func disclaim(_ attributes: inout posix_spawnattr_t?) -> Bool {
        typealias Disclaim = @convention(c) (UnsafeMutablePointer<posix_spawnattr_t?>, Int32) -> Int32
        guard let found = disclaiming else { return false }
        return unsafeBitCast(found, to: Disclaim.self)(&attributes, 1) == 0
    }

    private static var disclaiming: UnsafeMutableRawPointer? {
        dlsym(UnsafeMutableRawPointer(bitPattern: -2), "responsibility_spawnattrs_setdisclaim")
    }

    /// False if this macOS cannot refuse the permissions, so trying again does not help.
    package static var isPossible: Bool { disclaiming != nil }

    // MARK: Its port

    package static func freePort() -> UInt16? {
        let probe = socket(AF_INET, SOCK_STREAM, 0)
        guard probe >= 0 else { return nil }
        defer { Darwin.close(probe) }
        var address = sockaddr_in()
        address.sin_family = sa_family_t(AF_INET)
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        var size = socklen_t(MemoryLayout<sockaddr_in>.size)
        let isBound = withUnsafeMutablePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(probe, $0, size) == 0 && getsockname(probe, $0, &size) == 0 }
        }
        return isBound ? UInt16(bigEndian: address.sin_port) : nil
    }

    /// Which process of this program listens there. Nil if none does: another program could have taken the port first.
    package func listener(on port: UInt16) -> pid_t? { holder { $0.tcpsi_state == TSI_S_LISTEN && Self.number($0.tcpsi_ini.insi_lport) == port } }

    /// Whether it is this program that has the other end of a connection from our port `ours`. NeMo-Speech.cpp shares its port
    /// (SO_REUSEPORT), so another program of the same person can listen there as well, and macOS gives it the new connections.
    package func holds(_ port: UInt16, from ours: UInt16) -> Bool {
        let holder = holder {
            let ends = $0.tcpsi_ini
            return $0.tcpsi_state == TSI_S_ESTABLISHED && Self.number(ends.insi_lport) == port && Self.number(ends.insi_fport) == ours
                && ends.insi_faddr.ina_46.i46a_addr4.s_addr == inet_addr("127.0.0.1")
        }
        return holder != nil
    }

    private static func number(_ port: Int32) -> UInt16 { UInt16(bigEndian: UInt16(truncatingIfNeeded: port)) }

    private func holder(_ wanted: (tcp_sockinfo) -> Bool) -> pid_t? {
        var group = [pid_t](repeating: 0, count: 64)
        proc_listpgrppids(pid, &group, Int32(MemoryLayout<pid_t>.stride * group.count))
        return group.first { $0 > 0 && Self.hasSocket($0, wanted) }
    }

    private static func hasSocket(_ pid: pid_t, _ wanted: (tcp_sockinfo) -> Bool) -> Bool {
        var open = [proc_fdinfo](repeating: proc_fdinfo(), count: 1024)
        let bytes = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, &open, Int32(MemoryLayout<proc_fdinfo>.stride * open.count))
        guard bytes > 0 else { return false }
        return open.prefix(Int(bytes) / MemoryLayout<proc_fdinfo>.stride).contains {
            guard $0.proc_fdtype == UInt32(PROX_FDTYPE_SOCKET) else { return false }
            var info = socket_fdinfo()
            let size = Int32(MemoryLayout<socket_fdinfo>.size)
            guard proc_pidfdinfo(pid, $0.proc_fd, PROC_PIDFDSOCKETINFO, &info, size) == size, info.psi.soi_kind == SOCKINFO_TCP else { return false }
            return wanted(info.psi.soi_proto.pri_tcp)
        }
    }
}
