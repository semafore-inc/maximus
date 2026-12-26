import Foundation

enum Tool {
    /// Runs a small program, and says whether it did its work in time. Otherwise it is ended.
    ///
    /// `Process.waitUntilExit` has no limit, and was seen to miss the end of a program.
    static func succeeds(_ path: String, _ arguments: [String], within limit: DispatchTimeInterval) throws -> Bool {
        let (tool, over) = (Process(), DispatchSemaphore(value: 0))
        tool.executableURL = URL(filePath: path)
        tool.arguments = arguments
        tool.standardInput = FileHandle.nullDevice
        tool.terminationHandler = { _ in over.signal() }
        try tool.run()
        guard over.wait(timeout: .now() + limit) == .success else {
            kill(tool.processIdentifier, SIGKILL)
            _ = over.wait(timeout: .now() + 1)  // it may still be writing
            return false
        }
        return tool.terminationReason == .exit && tool.terminationStatus == 0
    }
}
