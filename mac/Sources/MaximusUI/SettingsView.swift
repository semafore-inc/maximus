import AppKit
import MaximusKit
import MaximusLink
import MaximusSignIn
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
                Text("Model speed, keep focus and custom instructions are only saved for now. The server does not take them yet.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            Section("Privacy") {
                Picker("Maximus sees your screen", selection: Binding(get: { model.settings.isLive }, set: { model.chooseLive($0) })) {
                    Text("All the time while it is open").tag(true)
                    Text("Only while it works on a request").tag(false)
                }
                Text("“All the time” ends while you pause it on the bar, lock the Mac or let it sleep. A screen on which nothing changes sends nothing.")
                    .font(.callout).foregroundStyle(.secondary)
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
                Text("It can then see your screen and click in your apps, within the permissions macOS gives it. \(whereItGoes) You can turn it off here at any time.")
            }
            Text("Off means that Maximus only uses its practice window.").font(.callout).foregroundStyle(.secondary)
        }
        if let problem = model.problem { Label(problem, systemImage: "exclamationmark.triangle") }
        if let live = model.live, let tryOut = live.tryOut { TryOutView(tryOut: tryOut) { live.session.submit($0.words) } }
    }

    private var whereItGoes: String {
        guard let server = model.serverName else { return "Nothing is sent anywhere, because no server is connected." }
        if model.settings.isLive {
            return "Your screen goes to \(server) all the time while Maximus is open, and your requests too. What you say goes there while the microphone is on."
        }
        return "While it works on a request, your screen and your requests go to \(server). What you say goes there while the microphone is on."
    }
}

struct TryOutView: View {
    let tryOut: any TryingOut
    /// Each button is a request from the person, just as if they had typed its words.
    let ask: (TryOutStep) -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Try each part").font(.headline)
            Text("The last six wait 3 seconds. Use them to put the pointer over a control in another app, or to click in its window or in an empty document.")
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
    /// Empty again as soon as it is saved. The saved one is never shown.
    @State private var token = ""
    /// Typing an address is not yet a choice.
    @State private var isEntering = false

    private enum Choice: Hashable { case none, semafore, ownApp, server, mac }

    private var choice: Binding<Choice> {
        Binding {
            if isEntering { return .server }
            return switch model.settings.destination {
            case .notChosen: .none
            case .semafore: model.account == nil ? .none : .semafore
            case .ownApp: model.ownApp == nil ? .none : .ownApp
            case .server: .server
            case .thisMac: .mac
            }
        } set: { choice in
            isEntering = choice == .server
            switch choice {
            case .none: model.choose(.notChosen)
            case .semafore: model.choose(.semafore)
            case .ownApp: model.choose(.ownApp)
            case .mac: model.choose(.thisMac)
            case .server: break
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Picker("Maximus runs on", selection: choice) {
                Text("Not chosen").tag(Choice.none)
                if model.account != nil { Text("Semafore").tag(Choice.semafore) }
                if model.offersOwnApp { Text("My own app at Semafore").tag(Choice.ownApp) }
                Text("My server").tag(Choice.server)
                Text("This Mac").tag(Choice.mac)
            }
            if choice.wrappedValue == .server { fields }
            Text(explanation).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if let problem = model.serverProblem {
                Label(problem, systemImage: "exclamationmark.triangle").fixedSize(horizontal: false, vertical: true)
            }
            if model.live != nil, model.usesServer { status }
            if choice.wrappedValue == .semafore, let account = model.account {
                Divider()
                AccountPanel(account: account)
            }
            if choice.wrappedValue == .ownApp, let app = model.ownApp {
                Divider()
                OwnAppPanel(app: app)
            }
        }
        .onAppear {
            if case .server(let saved) = model.settings.destination { address = saved }
            model.ownApp?.look()  // whether there is a key decides whether it is offered
        }
    }

    @ViewBuilder private var fields: some View {
        TextField("Server address", text: $address, prompt: Text("maximus.example.com")).onSubmit(save)
        SecureField("Token", text: $token, prompt: Text("Leave empty to keep the saved one")).onSubmit(save)
        HStack {
            Button(model.live != nil && model.canConnect ? "Save and connect" : "Save", action: save)
                .disabled(address.isEmpty)
            Button("Forget the token") { model.forgetToken() }
                .disabled(model.settings.destination != .server(address: address))
                .help("Removes the token that is saved for this server")
        }
        Text("The token is kept in your Keychain. It only ever goes to this server.")
            .font(.callout).foregroundStyle(.secondary)
    }

    private func save() {
        guard model.useServer(address: address, token: token) else { return }
        token = ""
        isEntering = false
    }

    private var status: some View {
        let state = model.session.linkState
        return Label(state.words, systemImage: state.isReady ? "wifi" : "wifi.slash")
            .fixedSize(horizontal: false, vertical: true)
    }

    private var explanation: String {
        let what =
            switch choice.wrappedValue {
            case .none: "Nothing is chosen for you. Whoever runs it receives your screen, voice and requests while it works."
            case .semafore: "Semafore, the company behind Maximus, runs it for you. Your screen, voice and requests go there while it works. You need to sign in."
            case .ownApp: "You have deployed the Maximus server to Semafore, for yourself alone. Your screen, voice and requests go to that app while it works. Semafore counts the time of each session."
            case .server: "You run the model. Your screen, voice and requests go to this address. How long they are kept is up to that server."
            case .mac: "The server runs here, at \(ServerPlace.thisMac.host). Your screen, voice and requests go no further than that server."
            }
        guard choice.wrappedValue != .none else { return what }
        if !model.canConnect { return what + " This copy of Maximus was made without the connection to a server, so this is only saved." }
        return model.live == nil ? what + " Maximus connects once you let it use this computer in Settings." : what
    }
}
