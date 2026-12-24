import AppKit
import MaximusKit
import SwiftUI

public struct SettingsView: View {
    let model: AppModel
    @State private var hiddenApp = ""
    @State private var copied = false
    @State private var isConfirming = false

    public init(model: AppModel) { self.model = model }

    private func binding<T>(_ path: WritableKeyPath<AppSettings, T>) -> Binding<T> {
        Binding(get: { model.settings[keyPath: path] }, set: { value in model.change { $0[keyPath: path] = value } })
    }

    public var body: some View {
        Form {
            Section("Where it runs") { DestinationPicker(model: model) }
            Section {
                Picker("Open and minimise", selection: binding(\.shortcut)) {
                    ForEach(Shortcut.choices) { Text($0.words).tag($0) }
                }
                Picker("Place of the bar", selection: binding(\.corner)) {
                    Text("Top left").tag(BarCorner.left)
                    Text("Top centre").tag(BarCorner.centre)
                    Text("Top right").tag(BarCorner.right)
                }
                Picker("Text size", selection: binding(\.textSize)) {
                    Text("Standard").tag(TextSize.standard)
                    Text("Large").tag(TextSize.large)
                    Text("Larger").tag(TextSize.larger)
                }
            }
            Section("How it works for you") {
                TextField("Custom instructions", text: binding(\.instructions), prompt: Text("Use British spelling."), axis: .vertical)
                    .lineLimit(2...5)
                Picker("Action speed", selection: binding(\.actionSpeed)) {
                    ForEach(ActionSpeed.allCases, id: \.self) { Text($0.rawValue.capitalized).tag($0) }
                }
                Picker("Model speed", selection: binding(\.modelSpeed)) {
                    ForEach(ModelSpeed.allCases, id: \.self) { Text($0.rawValue.capitalized).tag($0) }
                }
                Picker("Keep focus on your app", selection: binding(\.keepFocus)) {
                    ForEach(KeepFocus.allCases, id: \.self) { Text($0.rawValue.capitalized).tag($0) }
                }
                Text("Model speed, keep focus and custom instructions are saved now and take effect once there is a server.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            Section("Privacy") {
                hiddenApps
                LabeledContent("Memory") { Button("Forget everything") { model.session.clearMemory() } }
                LabeledContent("Activity log") {
                    Button(copied ? "Copied" : "Copy log") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(model.session.log.joined(separator: "\n"), forType: .string)
                        copied = true
                    }
                }
                LabeledContent("Sending, buying and deleting", value: "Always waits for your yes")
                LabeledContent("Passwords", value: "Always left to you")
            }
            Section("This computer") { thisComputer }
        }
        .formStyle(.grouped)
        .frame(minWidth: 520, minHeight: 560)
    }

    @ViewBuilder private var hiddenApps: some View {
        ForEach(model.settings.hiddenApps, id: \.self) { app in
            LabeledContent(app) {
                Button("Show again") { model.change { $0.hiddenApps.removeAll { $0 == app } } }
                    .accessibilityLabel("Stop hiding \(app)")
            }
        }
        Menu("Hide an app from Maximus...") {
            ForEach(runningApps, id: \.id) { app in
                Button(app.name) { model.change { $0.hiddenApps.append(app.id) } }
            }
        }
        Text("Hidden apps are left out of every picture before it is made. Maximus does not read them, click in them or type into them.").font(.callout).foregroundStyle(.secondary)
    }

    private var runningApps: [(id: String, name: String)] {
        NSWorkspace.shared.runningApplications.compactMap { app in
            guard app.activationPolicy == .regular, let id = app.bundleIdentifier, let name = app.localizedName,
                !model.settings.hiddenApps.contains(id)
            else { return nil }
            return (id, name)
        }
        .sorted { $0.1.localizedCaseInsensitiveCompare($1.1) == .orderedAscending }
    }

    @ViewBuilder private var thisComputer: some View {
        if let obstacle = model.liveObstacle {
            Text(obstacle)
        } else {
            Toggle(
                "Use my real screen, microphone and input",
                isOn: Binding(
                    get: { model.live != nil }, set: { on in if on { isConfirming = true } else { model.useThisComputer(false) } })
            )
            .confirmationDialog("Let Maximus use this computer?", isPresented: $isConfirming) {
                Button("Turn it on") { model.useThisComputer(true) }
                Button("Not now", role: .cancel) {}
            } message: {
                Text("It can then see your screen and click in your apps, within the permissions macOS gives it. Nothing is sent anywhere, because there is no server yet. You can turn it off here at any time.")
            }
            Text("Off means that Maximus only uses its practice window.").font(.callout).foregroundStyle(.secondary)
        }
        if let problem = model.problem { Label(problem, systemImage: "exclamationmark.triangle") }
        if let live = model.live { TryOutView(tryOut: live.tryOut) { live.session.submit($0.words) } }
    }
}

struct TryOutView: View {
    let tryOut: any TryingOut
    /// Each button is a request from the person, just as if they had typed its words.
    let ask: (TryOutStep) -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Try each part").font(.headline)
            Text("The last five wait 3 seconds. Use them to put the pointer over a control in another app, or to click in its window or in an empty document.")
                .font(.callout).foregroundStyle(.secondary)
            ForEach(TryOutStep.allCases) { step in
                Button(step.words) { ask(step) }.disabled(tryOut.isBusy)
            }
            Text(tryOut.outcome).font(.callout).textSelection(.enabled)
            if let picture = tryOut.picture {
                Image(decorative: picture, scale: 1).resizable().scaledToFit().frame(maxHeight: 200).border(.secondary)
                    .accessibilityLabel("The last picture of your screen. It is only shown here and is not saved")
            }
        }
    }
}

struct DestinationPicker: View {
    let model: AppModel
    @State private var address = ""

    private enum Choice: Hashable { case none, semafore, server, mac }

    private var choice: Binding<Choice> {
        Binding {
            switch model.settings.destination {
            case .notChosen: .none
            case .semafore: .semafore
            case .server: .server
            case .thisMac: .mac
            }
        } set: { choice in
            model.change {
                $0.destination =
                    switch choice {
                    case .none: .notChosen
                    case .semafore: .semafore
                    case .server: .server(address: address)
                    case .mac: .thisMac
                    }
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Picker("Maximus runs on", selection: choice) {
                if choice.wrappedValue == .none { Text("Choose...").tag(Choice.none) }
                Text("Semafore").tag(Choice.semafore)
                Text("My server").tag(Choice.server)
                Text("This Mac").tag(Choice.mac)
            }
            if choice.wrappedValue == .server {
                TextField("Server address", text: $address, prompt: Text("my-server.local"))
                    .onChange(of: address) { model.change { $0.destination = .server(address: address) } }
            }
            Text(explanation).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        .onAppear { if case .server(let saved) = model.settings.destination { address = saved } }
    }

    private var explanation: String {
        let what =
            switch choice.wrappedValue {
            case .none: "Nothing is chosen for you. Whoever runs it receives your screen, voice and requests while it works."
            case .semafore: "Semafore runs the model. Your screen, voice and requests go there while it works."
            case .server: "You run the model. Your screen, voice and requests go to this address. How long they are kept is up to that server."
            case .mac: "The model runs here. Your screen, voice and requests stay on this Mac."
            }
        return what + " There is no server to connect to yet, so for now this is only saved."
    }
}
