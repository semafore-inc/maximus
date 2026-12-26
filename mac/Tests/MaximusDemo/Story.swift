import Foundation
import MaximusKit

/// What the demo plays on the person's behalf.
public enum PersonMove: Sendable, Equatable {
    case talk
    case takeOver
    case stop
    case removeDrawing(String)
    case clearDrawings
    /// Played for every question when nobody is there to answer. Otherwise the story waits for a real press.
    case sayYes
}

public enum Step: Sendable {
    case caption(String)
    /// Speech that goes on while the next steps run.
    case hear(String, overMs: UInt64)
    case untilHeard
    case pause(UInt64)
    /// A changed request raises `rev`; more detail for the same request does not.
    case task(String, state: String = "working", changed: Bool = false)
    case act(String, [String: JSONValue])
    /// A step sent under the number from before a Stop, to show that it is dropped.
    case late(String, [String: JSONValue])
    case until([String])
    case say(String)
    case person(PersonMove)
    case connection(Bool)
    case ifDone(String, then: [Step], otherwise: [Step])
}

public struct Chapter: Sendable, Identifiable {
    public let id: String
    public let title: String
    /// What the person can type to play this chapter, and the words that find it.
    public let request: String
    let words: [String]
    let setUp: @MainActor @Sendable (PracticeWorld) -> Void
    public let steps: [Step]
}

@MainActor public enum Story {
    public static let message = """
        Hi Priya,

        Here is the spring bookings chart you asked for. Harbour loop grew every month, from 42 in March to 96 in June.

        Best,
        Marta
        """

    /// `partial` is a step sent while the person is still speaking. `clear` says that this part of the sentence is settled,
    /// which is enough to move around, never to change something.
    static func click(_ id: String, partial: Bool = false, clear: Bool = false) -> Step {
        guard let control = PracticeWorld.find(id) else { preconditionFailure("The script names a missing control: \(id)") }
        return .act(
            "click \(id)",
            [
                "kind": "click", "x": .number(control.centre.x), "y": .number(control.centre.y),
                "target": Target(label: control.label, role: control.role).json, "from_partial": .bool(partial),
                "clause_clear": .bool(clear),
            ])
    }

    static func type(_ text: String, into id: String, name: String? = nil) -> Step {
        guard let control = PracticeWorld.find(id) else { preconditionFailure("The script names a missing control: \(id)") }
        return .act(
            name ?? "type \(id)",
            ["kind": "type", "text": .string(text), "target": Target(label: control.label, role: control.role).json])
    }

    private static func draw(_ name: String, _ kind: String, _ id: String, _ text: String, pad: Double = 14) -> Step {
        let place = PracticeWorld.find(id)?.place.insetBy(dx: -pad, dy: -pad) ?? .zero
        return .act(
            name,
            [
                "kind": .string(kind), "x": .number(place.midX), "y": .number(place.midY), "w": .number(place.width),
                "h": .number(place.height), "text": .string(text),
            ])
    }

    private static func withBars(_ world: PracticeWorld) {
        world.chart = .bar
        world.legend = .right
    }

    public static let chapters: [Chapter] = [
        Chapter(
            id: "chart", title: "While you speak", request: "Open the bookings, turn them into a bar chart and put the legend at the bottom",
            words: ["bar chart"], setUp: { $0.tab = .draft },
            steps: [
                .caption("The right page opens while you are still speaking. Changes wait until you have finished."),
                .person(.talk),
                .hear("Open the bookings, turn them into a bar chart and put the legend at the bottom", overMs: 5200),
                .pause(1300),
                .task("Opening the bookings"),
                click("tab-Bookings", partial: true, clear: true),
                .until(["click tab-Bookings"]),
                .untilHeard,
                .task("Changing the chart to bars"),
                click("Bar"),
                .until(["click Bar"]),
                .task("Moving the legend to the bottom"),
                click("Legend bottom"),
                .until(["click Legend bottom"]),
                .task("Chart changed", state: "done"),
                .say("Bar chart, with the legend at the bottom."),
                .pause(1800),
            ]),
        Chapter(
            id: "correction", title: "You change your mind", request: "Make it a pie, no, keep the bars and put the legend on the right",
            words: ["legend", "keep", "pie"],
            setUp: {
                $0.chart = .bar
                $0.legend = .bottom
            },
            steps: [
                .caption("There is no separate step for a correction. The pie never happens, and the bars stay."),
                .person(.talk),
                .hear("Make it a pie... no, keep the bars and put the legend on the right", overMs: 5600),
                .pause(1500),
                .task("Changing the chart to a pie"),
                click("Pie", partial: true),
                .pause(300),
                .task("Moving the legend right", changed: true),
                .until(["click Pie"]),
                .untilHeard,
                click("Legend right"),
                .until(["click Legend right"]),
                .task("Legend moved", state: "done"),
                .say("Kept the bars. The legend is on the right."),
                .pause(1800),
            ]),
        Chapter(
            id: "drawings", title: "It shows you", request: "Show me how to change the chart",
            words: ["show me", "how do", "draw", "where"], setUp: withBars,
            steps: [
                .caption("It draws on top of the window and presses nothing. Point at a drawing to find its X."),
                .person(.talk),
                .hear("Show me how to change the chart myself", overMs: 2200),
                .untilHeard,
                .task("Drawing the steps"),
                draw("mark 1", "circle", "Line", "1. Pick a type"),
                .pause(500),
                draw("mark 2", "highlight", "Legend bottom", "2. Place the legend", pad: 6),
                .pause(500),
                .act("mark 3", ["kind": "arrow", "x": 560, "y": 250, "x2": 700, "y2": 195, "text": "The choices are here"]),
                .act("mark 4", ["kind": "note", "x": 90, "y": 900, "text": "The numbers in the sheet stay as they are"]),
                .task("Steps drawn", state: "done"),
                .say("Two steps. You do the clicking."),
                .pause(2600),
                .person(.removeDrawing("mark 4")),
                .caption("You remove one with its X. “Clear that” removes the rest."),
                .pause(1600),
                .person(.clearDrawings),
                .pause(900),
            ]),
        Chapter(
            id: "takeover", title: "You take over", request: "Add a total row in bold",
            words: ["total", "bold"], setUp: withBars,
            steps: [
                .caption("“Add a total row in bold.” It clicks a cell and types."),
                .person(.talk),
                .hear("Add a total row in bold", overMs: 1500),
                .untilHeard,
                .task("Adding totals"),
                click("total-0"), type(PracticeWorld.total(0), into: "total-0"),
                click("total-1"),
                .pause(200),
                .caption("You move the mouse, and it pauses at once. When you stop, it looks again and carries on."),
                .person(.takeOver),
                .pause(700),
                .person(.takeOver),
                type(PracticeWorld.total(1), into: "total-1"),
                click("total-2"), type(PracticeWorld.total(2), into: "total-2"),
                click("total-3"), type(PracticeWorld.total(3), into: "total-3"),
                .task("Making it bold"),
                click("Bold"),
                .until(["click Bold"]),
                .task("Totals added", state: "done"),
                .say("Total row added, in bold."),
                .pause(1600),
            ]),
        Chapter(
            id: "stop", title: "You stop it", request: "Count to twenty in the notes",
            words: ["count", "notes"], setUp: withBars,
            steps: [
                .caption("“Count to twenty in the notes.”"),
                .person(.talk),
                .hear("Count to twenty in the notes", overMs: 1500),
                .untilHeard,
                .task("Counting in the notes"),
                click("notes"),
                type(
                    "one, two, three, four, five, six, seven, eight, nine, ten, eleven, twelve, thirteen, fourteen, fifteen, "
                        + "sixteen, seventeen, eighteen, nineteen, twenty", into: "notes"),
                .until(["click notes"]),
                .pause(1100),
                .caption("Stop, or Escape twice within a second. It works on this Mac, without waiting for the server."),
                .person(.stop),
                .pause(400),
                .late("late click", ["kind": "click", "x": 845, "y": 197, "target": ["label": "Line", "role": "button"]]),
                .pause(1800),
            ]),
        Chapter(
            id: "offline", title: "The connection drops", request: "What happens offline?",
            words: ["offline", "connection"], setUp: withBars,
            steps: [
                .caption("The connection drops half way. Nothing runs while it is gone."),
                .person(.talk),
                .hear("Put the legend at the top", overMs: 1500),
                .untilHeard,
                .task("Moving the legend to the top"),
                click("Legend top"),
                .pause(200),
                .connection(false),
                .pause(2200),
                .caption("It is back. It looks first, sees that the legend has not moved, and only then tries again."),
                .connection(true),
                .task("Looking again", changed: true),
                .pause(900),
                .task("Moving the legend to the top"),
                .act("second try", {
                    if case .act(_, let fields) = click("Legend top") { fields } else { [:] }
                }()),
                .until(["second try"]),
                .task("Legend moved", state: "done"),
                .say("The legend is at the top."),
                .pause(1500),
            ]),
        Chapter(
            id: "email", title: "It asks first", request: "Email the chart to Priya",
            words: ["mail", "priya", "send"], setUp: withBars,
            steps: [
                .caption("“Email the chart to Priya.” It writes the draft, and asks before text with line breaks, which can send in some apps."),
                .person(.talk),
                .hear("Email the chart to Priya", overMs: 1500),
                .untilHeard,
                .task("Writing to Priya"),
                click("tab-Draft"),
                click("to"), type("priya@example.com", into: "to"),
                click("subject"), type("Spring bookings chart", into: "subject"),
                click("body"), type(message, into: "body"),
                .until(["type body"]),
                .caption("Attaching a file sends nothing yet, so it does not ask."),
                click("Attach chart"),
                .until(["click Attach chart"]),
                .caption("Sending waits for a clear yes from you. There is no countdown, and Maximus cannot press it."),
                click("Send"),
                .until(["click Send"]),
                .ifDone(
                    "click Send",
                    then: [
                        .task("Email sent", state: "done"), .say("Sent to priya@example.com."),
                        .caption("Each yes covered one step. The next email asks again."),
                    ],
                    otherwise: [
                        .task("Not sent", state: "done"), .say("Not sent. The draft is still open."),
                        .caption("You said no. Nothing was sent."),
                    ]),
                .pause(1800),
            ]),
    ]

    /// How any chapter ends when the person says no to a question, unless the chapter has its own ending for it.
    static let saidNo: [Step] = [
        .task("Not done", state: "done"), .say("I stopped there, as you said no."),
        .caption("You said no, so that step and everything after it was left out."), .pause(1800),
    ]
}
