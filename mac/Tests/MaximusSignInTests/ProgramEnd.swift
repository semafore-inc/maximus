import Foundation
import Testing

/// Waits for the end of a program that a test started, but not for ever. `Process.waitUntilExit` has no limit, and can miss the end.
struct ProgramEnd {
    private let process: Process
    private let name: String
    /// From the beginning, because the end can come when no test runs any more.
    private let test = Test.current?.name ?? "a test without a name"
    private let ended = DispatchSemaphore(value: 0)

    /// Before the program starts.
    init(of process: Process, called name: String) {
        (self.process, self.name) = (process, name)
        process.terminationHandler = { [ended] _ in ended.signal() }
    }

    /// Ends the program after the limit, and fails the test.
    /// - Parameter afterAsking: how long it may still take to end what it started itself.
    func wait(_ seconds: Double, afterAsking: Double = 10) {
        guard process.isRunning, !hasEnded(within: seconds) else { return }
        process.interrupt()
        if !hasEnded(within: afterAsking) {
            kill(process.processIdentifier, SIGKILL)
            _ = hasEnded(within: 5)
        }
        Issue.record("\(name), started by \(test), did not end within \(seconds) seconds, so it was ended.")
    }

    private func hasEnded(within seconds: Double) -> Bool {
        ended.wait(timeout: .now() + seconds) == .success || !process.isRunning
    }
}
