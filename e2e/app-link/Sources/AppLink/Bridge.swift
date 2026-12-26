import CoreGraphics
import Foundation
import ImageIO
import MaximusKit
import MaximusLink
import MaximusSemafore
import MaximusSignIn

/// Joins the app's real connection to the test, which plays the rest of the app. One JSON object in each line, both ways.
@MainActor final class Bridge {
    private let link: ServerConnection
    private let own: OwnApp
    private let clock = SystemClock()
    private let wires: Wires

    @MainActor private final class Wires { weak var newest: CuttableWire? }

    init(_ own: OwnApp) {
        self.own = own
        let wires = Wires()
        self.wires = wires
        link = ServerConnection(clock: clock) { [entry = own.entry!] in
            CuttableWire(SemaforeWire(entry: entry)) { wires.newest = $0 }
        }
        link.onEvent = { [weak self] in self?.hand(on: $0) }
    }

    // MARK: From the server

    private func hand(on event: ServerEvent) {
        switch event {
        case .connection(let up): say("connection", ["up": .bool(up)])
        case .ready(let message): say("ready", ["message": message])
        case .task(let message): say("task", ["message": message])
        case .action(let message): say("action", ["message": message])
        case .say(let message): say("say", ["message": message])
        case .seen(let message): say("seen", ["message": message])
        case .link(let state): say("link", ["words": .string(state.words), "state": .string(name(of: state)), "settings": .string(own.problem ?? "")])
        case .problem(let words): say("problem", ["words": .string(words)])
        case .speech: break
        }
    }

    private func name(of state: LinkState) -> String {
        switch state {
        case .none: "none"
        case .resting: "resting"
        case .connecting: "connecting"
        case .connected: "connected"
        case .tryingAgain: "trying_again"
        case .moving: "moving"
        case .waiting(let wait): "waiting:\(wait.state)"
        case .refused: "refused"
        }
    }

    private func say(_ name: String, _ fields: [String: JSONValue]) {
        Self.write(.object(fields.merging(["says": .string(name), "at": .number(Double(clock.nowMs))]) { $1 }))
    }

    static func write(_ line: JSONValue) { FileHandle.standardOutput.write(Data((line.text + "\n").utf8)) }

    // MARK: From the test

    func take(_ line: String) {
        guard let order = try? JSONValue(parsing: line), let what = order["do"]?.string else {
            return say("problem", ["words": "An order could not be read."])
        }
        switch what {
        case "connect": link.connect()
        case "disconnect": link.disconnect()
        case "cut": wires.newest?.cut()
        case "send": if let track = order["track"]?.string, let payload = order["payload"] { link.send(track: track, payload: payload) }
        case "picture": show(order)
        case "pace": link.pace(order["rate"]?.int)
        case "drop": if order["why"]?.string == "stopped" { link.drop(.stopped) } else { link.drop(.requestOver) }
        default: say("problem", ["words": .string("Unknown order: \(what)")])
        }
    }

    private func show(_ order: JSONValue) {
        guard let number = order["number"]?.int, let text = order["png"]?.string, let data = Data(base64Encoded: text),
            let source = CGImageSourceCreateWithData(data as CFData, nil), let image = CGImageSourceCreateImageAtIndex(source, 0, nil)
        else { return say("problem", ["words": "A picture could not be read."]) }
        let taken = order["taken_at"]?.number.map { UInt64(max(0, $0)) }
        link.send(CapturedFrame(number: number, display: 1, image: image, changed: [], isFull: order["full"]?.bool ?? true, takenAt: taken))
    }
}
