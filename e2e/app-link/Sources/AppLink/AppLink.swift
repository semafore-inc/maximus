import Foundation
import MaximusKit

/// Reads orders from the test until it closes its end, and ends then.
@main struct AppLink {
    @MainActor static func main() async {
        let own: Way.Opened
        do { own = try Way(Array(CommandLine.arguments.dropFirst())).open() } catch {
            Bridge.write(["says": "unusable", "words": .string(error.words)])
            exit(2)
        }
        let bridge = Bridge(own)
        Bridge.write(["says": "here"])
        let lines = AsyncStream<String> { lines in
            Thread.detachNewThread {
                while let line = readLine() { lines.yield(line) }
                lines.finish()
            }
        }
        for await line in lines { bridge.take(line) }
        bridge.take(#"{"do":"disconnect"}"#)
    }
}
