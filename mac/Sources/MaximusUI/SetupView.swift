import MaximusKit
import SwiftUI

public enum SetupStep: Int, CaseIterable, Sendable {
    case destination, screen, accessibility, microphone, shortcut, practice

    var name: String {
        switch self {
        case .destination: "Where it runs"
        case .screen: "Screen Recording"
        case .accessibility: "Accessibility"
        case .microphone: "Microphone"
        case .shortcut: "Shortcut"
        case .practice: "Practise"
        }
    }
    var permission: Permission? {
        switch self {
        case .screen: .screen
        case .accessibility: .accessibility
        case .microphone: .microphone
        default: nil
        }
    }
    var title: String {
        switch self {
        case .destination: "Where should Maximus run?"
        case .screen: "Let Maximus see the screen"
        case .accessibility: "Let Maximus click and type"
        case .microphone: "Talk to it, if you like"
        case .shortcut: "Choose a shortcut"
        case .practice: "Try it in a practice window"
        }
    }
}

extension SetupStep {
    /// The button that goes on. It is always there, so no choice and no permission can block the way.
    func nextWords(destination: Destination, state: PermissionState?) -> String {
        if self == .practice { return "Open the practice window" }
        if self == .destination, destination == .notChosen { return "Choose later" }
        return permission != nil && state != .allowed ? "Skip for now" : "Continue"
    }
}

/// First run. Every step can be skipped, and says what still works without it.
public struct SetupView: View {
    let model: AppModel
    let finish: () -> Void
    @State private var step: SetupStep
    @State private var states: [Permission: PermissionState] = [:]
    @State private var asked: Set<Permission> = []
    @AccessibilityFocusState private var onTitle: Bool

    public init(model: AppModel, step: SetupStep = .destination, finish: @escaping () -> Void) {
        self.model = model
        _step = State(initialValue: step)
        self.finish = finish
    }

    public var body: some View {
        HStack(spacing: 0) {
            steps
            VStack(alignment: .leading, spacing: 12) {
                Text(step.title).sized(19, .semibold).accessibilityAddTraits(.isHeader).accessibilityFocused($onTitle)
                VStack(alignment: .leading, spacing: 12) { content }.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                buttons
            }
            .padding(22)
        }
        .frame(minWidth: 660, minHeight: 400)
        .background(Look.card)
        .onAppear(perform: look)
        .onChange(of: step) {
            look()
            onTitle = true
        }
        // The person may turn a switch on in System Settings and come back.
        .task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                look()
            }
        }
    }

    private func look() {
        states = Dictionary(uniqueKeysWithValues: Permission.allCases.map { ($0, model.permissions.state($0)) })
    }

    private var steps: some View {
        VStack(alignment: .leading, spacing: 14) {
            Logo(size: 30)
            Text("Set up Maximus").sized(15, .semibold)
            ForEach(SetupStep.allCases, id: \.self) { item in
                Label(item.name, systemImage: icon(item))
                    .sized(13, item == step ? .bold : .regular).labelStyle(TightLabel())
                    .accessibilityAddTraits(item == step ? .isSelected : [])
            }
            Spacer()
        }
        .foregroundStyle(.white)
        .padding(20)
        .frame(width: 190, alignment: .leading)
        .frame(maxHeight: .infinity)
        .background(Color(red: 0.12, green: 0.227, blue: 0.29))
    }

    private func icon(_ item: SetupStep) -> String {
        if item == step { return "arrow.right.circle.fill" }
        guard item.rawValue < step.rawValue else { return "circle" }
        guard let permission = item.permission else { return "checkmark.circle" }
        return states[permission] == .allowed ? "checkmark.circle" : "minus.circle"
    }

    @ViewBuilder private var content: some View {
        if let permission = step.permission {
            permissionPage(permission)
        } else {
            switch step {
            case .destination:
                Text("It needs to see your screen to help. Choose who receives it.").sized(13)
                DestinationPicker(model: model)
            case .shortcut:
                Text("It opens Maximus from any app. Press it again to minimise.").sized(13)
                Picker("Shortcut", selection: Binding(get: { model.settings.shortcut }, set: { new in model.change { $0.shortcut = new } })) {
                    ForEach(Shortcut.choices) { Text($0.words).tag($0) }
                }
                .pickerStyle(.radioGroup).labelsHidden()
                Text("If macOS uses Control and Space to change the keyboard language, choose another one here.")
                    .sized(12).foregroundStyle(Look.quiet)
                if let problem = model.problem { Label(problem, systemImage: "exclamationmark.triangle").sized(12) }
            default:
                Text("A made-up sheet, chart and message. Watch the story, or ask for something yourself.").sized(13)
                Text("Try Stop once: press it, or press Escape twice within a second. It always works, with or without a server.").sized(13)
                Text("Nothing in your real apps is touched.").sized(13, .semibold)
            }
        }
    }

    @ViewBuilder private func permissionPage(_ permission: Permission) -> some View {
        let state = states[permission] ?? .notYet
        Text(permission.why).sized(13).fixedSize(horizontal: false, vertical: true)
        Text(permission.without).sized(13).foregroundStyle(Look.quiet).fixedSize(horizontal: false, vertical: true)
        switch state {
        case .allowed:
            Label("Allowed", systemImage: "checkmark.circle.fill").sized(13, .semibold)
        case .refused:
            Label("macOS will not ask again. You can allow it in System Settings.", systemImage: "info.circle").sized(13)
            Button("Open System Settings") { model.permissions.openSettings(permission) }.buttonStyle(PillButton())
        case .notYet:
            HStack {
                Button("Ask macOS now") {
                    asked.insert(permission)
                    model.permissions.ask(permission)
                }
                .buttonStyle(PillButton(kind: .hot))
                Button("Open System Settings") { model.permissions.openSettings(permission) }.buttonStyle(PillButton())
            }
            if asked.contains(permission) {
                Text(
                    permission == .microphone
                        ? "Answer the question from macOS."
                        : "Turn on the switch next to Maximus. If Maximus is not in the list, press + and choose it. macOS may ask you to reopen Maximus."
                )
                .sized(12).foregroundStyle(Look.quiet).fixedSize(horizontal: false, vertical: true)
            }
        }
        if model.live == nil {
            Text("The practice window does not need this. You can also allow it later.").sized(12).foregroundStyle(Look.quiet)
        }
    }

    private var buttons: some View {
        HStack {
            if step.rawValue > 0 { Button("Back") { move(-1) }.buttonStyle(PillButton()) }
            Spacer()
            Button(step.nextWords(destination: model.settings.destination, state: step.permission.flatMap { states[$0] })) { step == .practice ? finish() : move(1) }
                .buttonStyle(PillButton(kind: .dark)).keyboardShortcut(.defaultAction)
        }
    }

    private func move(_ by: Int) { step = SetupStep(rawValue: step.rawValue + by) ?? step }
}
