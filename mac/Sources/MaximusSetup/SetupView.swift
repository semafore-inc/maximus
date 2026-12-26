import AppKit
import MaximusKit
import SwiftUI

extension SetupStep {
    var name: String {
        switch self {
        case .welcome: "Welcome"
        case .screen: "Seeing"
        case .accessibility: "Clicking"
        case .microphone: "Listening"
        case .data: "What is sent"
        case .stop: "Stopping"
        case .server: "Where it runs"
        case .hiddenApps: "Hidden apps"
        case .view: "When it looks"
        case .firstTask: "First request"
        }
    }
    var title: String {
        switch self {
        case .welcome: "Welcome to Maximus"
        case .screen: "Let Maximus see your screen"
        case .accessibility: "Let Maximus click and type"
        case .microphone: "Talk to it, if you like"
        case .data: "What is sent, and when"
        case .stop: "How to stop it"
        case .server: "Where should Maximus run?"
        case .hiddenApps: "Which apps should it never see?"
        case .view: "When may Maximus see your screen?"
        case .firstTask: "Your first request"
        }
    }
}

/// The frame around the pages: where you are, the page, and the way on.
struct SetupView: View {
    @Bindable var model: SetupModel
    @AccessibilityFocusState private var onTitle: Bool

    private var scale: CGFloat {
        NSFont.preferredFont(forTextStyle: .body).pointSize / 13 * model.host.settings.textSize.scale
    }

    var body: some View {
        HStack(spacing: 0) {
            if !model.isQuestion { side }
            VStack(alignment: .leading, spacing: 0) {
                // Larger text makes a page longer than the window. It scrolls then, and nothing is cut off.
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        Text(model.step.title).words(23, .bold).accessibilityAddTraits(.isHeader).accessibilityFocused($onTitle)
                        SetupPage(model: model)
                    }
                    .padding(26).frame(maxWidth: .infinity, alignment: .topLeading)
                }
                .id(model.step)
                Divider()
                buttons
            }
        }
        .frame(minWidth: 720, minHeight: 540)
        .background(Tone.page)
        .environment(\.setupScale, scale)
        .onChange(of: model.step) { onTitle = true }
        .onChange(of: model.serverProblem) { if let problem = model.serverProblem { AccessibilityNotification.Announcement(problem).post() } }
        .task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(500))
                model.look()
            }
        }
    }

    private var side: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Set up Maximus").words(15, .bold).padding(.bottom, 10).padding(.leading, 8)
            ForEach(SetupStep.allCases, id: \.self) { item in
                Button { model.go(to: item) } label: {
                    Label { Text(item.name).words(13, item == model.step ? .bold : .regular) } icon: {
                        Image(systemName: icon(item)).font(.system(size: 12 * scale)).frame(width: 16 * scale)
                    }
                    .padding(.vertical, 5).padding(.horizontal, 8).frame(maxWidth: .infinity, alignment: .leading)
                    .background(.white.opacity(item == model.step ? 0.16 : 0), in: .rect(cornerRadius: 7)).contentShape(.rect)
                }
                .buttonStyle(.plain)
                .reachable { model.go(to: item) }
                .accessibilityLabel("\(item.name)\(status(item))")
                .accessibilityAddTraits(item == model.step ? .isSelected : [])
            }
            Spacer()
        }
        .foregroundStyle(.white)
        .padding(.vertical, 24).padding(.horizontal, 12)
        .frame(width: 168 * min(scale, 1.35)).frame(maxHeight: .infinity)
        .background(Tone.side)
        .accessibilityElement(children: .contain).accessibilityLabel("Steps")
    }

    private func icon(_ item: SetupStep) -> String {
        if let permission = item.permission { return model.states[permission] == .allowed ? "checkmark.circle.fill" : "circle" }
        guard let here = SetupStep.allCases.firstIndex(of: model.step), let there = SetupStep.allCases.firstIndex(of: item) else { return "circle" }
        return there < here ? "checkmark.circle" : "circle"
    }

    private func status(_ item: SetupStep) -> String {
        item.permission.map { model.states[$0] == .allowed ? ", allowed" : ", not allowed" } ?? ""
    }

    private var buttons: some View {
        HStack(spacing: 10) {
            if model.step != .welcome, !model.isQuestion {
                SetupButton("Back") { model.goBack() }.keyboardShortcut("[", modifiers: .command)
            }
            Spacer()
            SetupButton(nextWords, kind: .main) { model.goOn() }.keyboardShortcut(.defaultAction)
        }
        .padding(.horizontal, 26).padding(.vertical, 14)
    }

    private var nextWords: String {
        if model.step == .firstTask { return "Finish" }
        if model.isQuestion { return "Save" }
        guard let permission = model.step.permission else { return "Continue" }
        return model.states[permission] == .allowed ? "Continue" : "Continue without it"
    }
}
