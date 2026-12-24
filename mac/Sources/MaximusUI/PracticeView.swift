import Charts
import MaximusDemo
import MaximusKit
import SwiftUI

/// A made-up window to practise in, and the controls that play the story.
public struct PracticeView: View {
    let model: AppModel
    @Environment(\.textScale) private var scale

    public init(model: AppModel) { self.model = model }

    public var body: some View {
        if let demo = model.demo {
            VStack(spacing: 0) {
                PracticeDesk(demo: demo)
                    .overlay { OverlayView(session: demo.session, person: demo.server.personPointer) }
                    .frame(minWidth: 860, minHeight: 520)
                Divider()
                StoryControls(server: demo.server) { model.session.stop() }
            }
            .background(Look.card)
        } else {
            VStack(spacing: 12) {
                Text("The practice window is off while Maximus uses this computer.").sized(14)
                Button("Go back to practising") { model.useThisComputer(false) }.buttonStyle(PillButton(kind: .hot))
            }
            .padding(60)
        }
    }
}

struct StoryControls: View {
    let server: ScriptedServer
    let stop: () -> Void
    @Environment(\.textScale) private var scale

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Button {
                    if server.isPlaying { stop() } else { server.playAll() }
                } label: {
                    Label(server.isPlaying ? "Stop the story" : "Play the story", systemImage: server.isPlaying ? "stop.fill" : "play.fill")
                }
                .buttonStyle(PillButton(kind: server.isPlaying ? .dark : .hot))
                ForEach(Story.chapters) { chapter in
                    Button(chapter.title) {
                        stop()
                        server.play(chapter)
                    }
                    .buttonStyle(PillButton(iconOnly: server.chapter?.id != chapter.id))
                    .help("You can also type: \(chapter.request)")
                    .accessibilityAddTraits(server.chapter?.id == chapter.id ? .isSelected : [])
                }
            }
            Text(server.caption).sized(13).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, minHeight: 20 * scale, alignment: .leading)
            Text("Practice only: a script plays the server, and sometimes you. Nothing is sent, and no other app is touched.")
                .sized(11).foregroundStyle(Look.quiet)
        }
        .padding(12)
    }
}

/// The made-up sheet, message and sign-in page. Always light, like many real apps, so drawings are tried on both.
struct PracticeDesk: View {
    let demo: Demo
    private var world: PracticeWorld { demo.world }

    var body: some View {
        GeometryReader { area in
            ZStack(alignment: .topLeading) {
                Color.white
                switch world.tab {
                case .bookings: sheet(area.size)
                case .draft: draft(area.size)
                case .signIn: signIn(area.size)
                }
                ForEach(world.controls) { control in
                    PracticeControlView(demo: demo, control: control)
                        .frame(width: control.place.width / 1000 * area.size.width, height: control.place.height / 1000 * area.size.height)
                        .position(x: control.place.midX / 1000 * area.size.width, y: control.place.midY / 1000 * area.size.height)
                }
            }
        }
        .environment(\.colorScheme, .light)
        .foregroundStyle(.black)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Practice window")
    }

    private func words(_ text: String, _ x: Double, _ y: Double, _ width: Double, _ area: CGSize, _ alignment: Alignment = .leading) -> some View {
        Text(text).font(.system(size: 13)).lineLimit(1)
            .frame(width: width / 1000 * area.width, height: 50 / 1000 * area.height, alignment: alignment)
            .offset(x: x / 1000 * area.width, y: y / 1000 * area.height)
    }

    @ViewBuilder private func sheet(_ area: CGSize) -> some View {
        ForEach(Array(PracticeWorld.months.enumerated()), id: \.offset) { index, month in
            words(month, 230 + 110 * Double(index), 105, 110, area, .center).fontWeight(.semibold)
        }
        ForEach(Array(PracticeWorld.routes.enumerated()), id: \.offset) { row, route in
            words(route.name, 40, 160 + 55 * Double(row), 180, area)
            ForEach(Array(route.values.enumerated()), id: \.offset) { index, value in
                words("\(value)", 230 + 110 * Double(index), 160 + 55 * Double(row), 110, area, .center).monospacedDigit()
            }
        }
        words("Total", 40, 327, 180, area).fontWeight(world.isBold ? .bold : .regular)
        words("Chart type", 720, 110, 250, area).fontWeight(.semibold)
        words("Legend", 720, 240, 250, area).fontWeight(.semibold)
        words("Notes", 720, 500, 250, area).fontWeight(.semibold)
        BookingsChart(chart: world.chart, legend: world.legend)
            .frame(width: 0.64 * area.width, height: 0.54 * area.height)
            .offset(x: 0.04 * area.width, y: 0.42 * area.height)
    }

    @ViewBuilder private func draft(_ area: CGSize) -> some View {
        words("To", 40, 135, 110, area, .trailing)
        words("Subject", 40, 210, 110, area, .trailing)
        words("Message", 40, 290, 110, area, .trailing)
        words(world.isAttached ? "Spring bookings chart is attached" : "No attachment", 380, 732, 440, area)
        if let last = world.sentTo.last { words("Sent to \(last)", 160, 862, 540, area).fontWeight(.semibold) }
    }

    @ViewBuilder private func signIn(_ area: CGSize) -> some View {
        words("A password is always left to you. Maximus does not look or type here.", 0, 330, 1000, area, .center)
    }
}

private struct PracticeControlView: View {
    let demo: Demo
    let control: PracticeControl
    private var world: PracticeWorld { demo.world }

    var body: some View {
        content
            .overlay {
                RoundedRectangle(cornerRadius: 6)
                    .strokeBorder(world.focus == control.id ? Color.blue : Color.black.opacity(0.3), lineWidth: world.focus == control.id ? 2.5 : 1)
            }
            .accessibilityLabel(control.label)
    }

    @ViewBuilder private var content: some View {
        if control.secure {
            SecureField(control.label, text: typed).textFieldStyle(.plain).padding(.horizontal, 8)
        } else if control.id == "body" || control.id == "notes" {
            TextEditor(text: typed).font(.system(size: 13)).scrollContentBackground(.hidden).padding(4)
        } else if control.role == "text field" {
            TextField(control.label, text: typed, prompt: Text("")).textFieldStyle(.plain)
                .font(.system(size: 13, weight: isTotal && world.isBold ? .bold : .regular))
                .multilineTextAlignment(isTotal ? .center : .leading).padding(.horizontal, 8)
                .frame(maxHeight: .infinity)
        } else {
            Button { demo.personPressed(control.id) } label: {
                Text(control.label)
                    .font(.system(size: 13, weight: isOn ? .bold : .regular)).lineLimit(1)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(isOn ? Color.blue.opacity(0.18) : .clear, in: .rect(cornerRadius: 6))
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(isOn ? .isSelected : [])
        }
    }

    /// Only the person's own typing comes through here. Maximus writes to the world directly.
    private var typed: Binding<String> {
        Binding(get: { world.text[control.id] ?? "" }, set: { demo.personTyped($0, into: control.id) })
    }

    private var isTotal: Bool { control.id.hasPrefix("total-") }

    private var isOn: Bool {
        control.id == world.chart.rawValue || control.id == world.legend.rawValue || control.id == "tab-\(world.tab.rawValue)"
            || (control.id == "Bold" && world.isBold)
    }
}

private struct BookingsChart: View {
    let chart: PracticeWorld.Chart
    let legend: PracticeWorld.Legend

    private struct Entry: Identifiable {
        let route: String
        let month: String
        let value: Int
        var id: String { route + month }
    }
    private static let entries = PracticeWorld.routes.flatMap { route in
        zip(PracticeWorld.months, route.values).map { Entry(route: route.name, month: $0, value: $1) }
    }
    private static let sums = PracticeWorld.routes.map { Entry(route: $0.name, month: "", value: $0.values.reduce(0, +)) }

    var body: some View {
        Chart {
            switch chart {
            case .line:
                ForEach(Self.entries) { entry in
                    LineMark(x: .value("Month", entry.month), y: .value("Bookings", entry.value))
                        .foregroundStyle(by: .value("Route", entry.route)).symbol(by: .value("Route", entry.route))
                }
            case .bar:
                ForEach(Self.entries) { entry in
                    BarMark(x: .value("Month", entry.month), y: .value("Bookings", entry.value))
                        .foregroundStyle(by: .value("Route", entry.route)).position(by: .value("Route", entry.route))
                }
            case .pie:
                ForEach(Self.sums) { entry in
                    SectorMark(angle: .value("Bookings", entry.value)).foregroundStyle(by: .value("Route", entry.route))
                }
            }
        }
        .chartLegend(position: legend == .top ? .top : legend == .bottom ? .bottom : .trailing)
        .chartForegroundStyleScale(range: [Color(red: 0.15, green: 0.49, blue: 0.88), Color(red: 0.96, green: 0.45, blue: 0.19), Color(red: 0, green: 0.62, blue: 0.5)])
        .accessibilityLabel("Bookings by month, \(chart.rawValue.lowercased()) chart, \(legend.rawValue.lowercased())")
    }
}
