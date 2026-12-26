import Foundation
import Testing

/// With small programs that every Mac has. They touch nothing.
@Suite struct ProgramEndTests {
    private func program(_ path: String, _ arguments: [String], input: Pipe = Pipe()) -> Process {
        let process = Process()
        (process.executableURL, process.arguments) = (URL(filePath: path), arguments)
        process.standardInput = input
        return process
    }

    @Test func oneThatEndsByItselfIsNoProblem() throws {
        let input = Pipe()
        let process = program("/bin/cat", [], input: input)
        let end = ProgramEnd(of: process, called: "cat")
        try process.run()
        try input.fileHandleForWriting.close()
        end.wait(20)
        #expect(!process.isRunning && process.terminationReason == .exit)
    }

    /// The second one does not listen when it is asked to end.
    @Test(arguments: ["exec sleep 600", "trap '' INT; echo ready; exec sleep 600"])
    func oneThatDoesNotEndIsEndedAndFailsTheTestByName(script: String) throws {
        let process = program("/bin/sh", ["-c", script]), output = Pipe()
        process.standardOutput = output
        let end = ProgramEnd(of: process, called: "the sleeper")
        try process.run()
        if script.contains("ready") { _ = output.fileHandleForReading.availableData }
        let start = ContinuousClock.now
        withKnownIssue {
            end.wait(0.2, afterAsking: 0.2)
        } matching: { issue in
            let text = issue.comments.map(\.rawValue).joined()
            return text.contains("the sleeper") && text.contains("oneThatDoesNotEndIsEndedAndFailsTheTestByName")
        }
        #expect(!process.isRunning && process.terminationReason == .uncaughtSignal)
        #expect(start.duration(to: .now) < .seconds(60))
    }

    /// `waitUntilExit` would crash the whole run then.
    @Test func oneThatNeverStartedIsNoProblem() {
        let process = program("/does/not/exist", [])
        let end = ProgramEnd(of: process, called: "nothing")
        #expect(throws: (any Error).self) { try process.run() }
        end.wait(0.2)
    }
}
