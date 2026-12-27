import MaximusKit
import SwiftUI

struct SetupPage: View {
    @Bindable var model: SetupModel

    var body: some View {
        if model.isQuestion {
            Text("Maximus can see your screen all the time, and not only while it works on a request. Nothing changes unless you choose it here.").words()
            ViewChoice(model: model)
        } else {
            switch model.step {
            case .connect: ConnectPage(model: model)
            case .screen, .accessibility, .microphone: if let permission = model.step.permission { PermissionPage(model: model, permission: permission) }
            }
        }
    }
}

struct TextSizeRow: View {
    let host: any SetupHost
    private static let names: [(TextSize, String)] = [(.standard, "Standard"), (.large, "Large"), (.larger, "Larger")]
    var body: some View {
        HStack(spacing: 8) {
            Text("Text size").words(13).accessibilityHidden(true)
            ForEach(Self.names, id: \.0) { size, name in
                let isOn = host.settings.textSize == size
                SetupButton(name, icon: isOn ? "checkmark" : nil) { host.change { $0.textSize = size } }
                    .accessibilityLabel("Text size: \(name)").accessibilityAddTraits(isOn ? .isSelected : [])
            }
        }
    }
}

private struct PermissionPage: View {
    let model: SetupModel
    let permission: Permission
    private var isAllowed: Bool { model.states[permission] == .allowed }

    var body: some View {
        Text(why).words()
        status
        switch permission {
        case .screen:
            if isAllowed { PointingPicture() }
            if model.showsViewChoice {
                Text("When may Maximus look?").words(15, .semibold).accessibilityAddTraits(.isHeader)
                ViewChoice(model: model)
            }
            HiddenLine(names: model.hiddenNames)
        case .accessibility:
            // Before the try, and before the first real step.
            StopPoints(escapeWorksEverywhere: isAllowed)
            if isAllowed { ClickTry(model: model) }
        case .microphone: HearingBox(model: model)
        }
        // The box above can be about a download, and this is not.
        Text(permission == .microphone ? "Without the microphone" : "Without it").words(15, .semibold).accessibilityAddTraits(.isHeader)
        Text(without).words(13.5).foregroundStyle(Tone.quiet)
        if permission == .microphone { Closing(model: model) }
    }

    private var why: String {
        switch permission {
        case .screen: "To help, Maximus has to see the buttons and text in your apps. Once it is allowed, you choose on this page when it may look. macOS calls this “Screen Recording”, but Maximus does not save a recording."
        case .accessibility: "This lets Maximus press buttons and type for you, and read the name of a button before it presses it. macOS calls this “Accessibility”."
        case .microphone: "This lets you speak instead of typing. Maximus listens while it is open and the bar says “Mic on”. One press there turns it off, and it stays off until you turn it on again. It pauses at password fields and while the Mac is locked or asleep."
        }
    }

    private var without: String {
        switch permission {
        case .screen: "Maximus cannot help you. It does nothing before it can see the screen."
        case .accessibility: "Maximus can still explain and point at things. You do the clicking."
        case .microphone: "You type what you want. Everything else is the same."
        }
    }

    private var list: String { permission.systemName }
    private var app: String { model.host.permissions.appName }

    @ViewBuilder private var status: some View {
        switch model.advice(for: permission) {
        case .allowed: Notice(.good, "Allowed. You can take it back at any time in System Settings, under Privacy & Security.")
        case .ask:
            Notice(.plain, permission == .microphone ? "macOS will ask you. Choose “Allow”." : "macOS will ask you and open System Settings. Turn on the switch next to “\(app)” there. You may have to enter your Mac's password.") {
                SetupButton("Allow...", kind: .hot) { model.ask(permission) }
            }
        case .turnOn:
            Notice(.plain, permission == .microphone ? "Waiting for your answer to macOS." : "Turn on the switch next to “\(app)” in System Settings. This page notices it by itself.") { openSettings }
            if permission == .accessibility { stuck }
        case .turnOnAndReopen:
            Notice(.plain, "Turn on the switch next to “\(app)” in System Settings. macOS often tells Maximus only after it was opened again. You come back to this page.") {
                HStack {
                    openSettings
                    SetupButton("Reopen Maximus", icon: "arrow.clockwise") { model.reopen() }
                }
            }
            stuck
        case .refused:
            Notice(.care, "You said no, and macOS does not ask twice. That is fine. If you change your mind, turn on “\(app)” in System Settings, under \(list).") { openSettings }
        case .takenBack:
            Notice(.care, permission == .microphone
                ? "This was on and is off now. If that was not on purpose: \(permission.renewal(for: app))"
                : "macOS allowed this before and refuses it now. \(permission.renewal(for: app)) After the minus button, press “Open System Settings” here once more, or it is not in the list.") {
                HStack {
                    openSettings
                    if permission == .screen { SetupButton("Reopen Maximus", icon: "arrow.clockwise") { model.reopen() } }
                }
            }
        }
    }

    private var openSettings: some View {
        SetupButton("Open System Settings", icon: "gear", kind: .hot) { model.ask(permission) }
    }

    private var stuck: some View {
        Text("Is “\(app)” not in that list? Press “Open System Settings” here once more, and macOS adds it. Only if the switch is on and nothing changes here, even after you reopened Maximus: select “\(app)” in the list, press the minus button, and then “Open System Settings” here again.")
            .words(13).foregroundStyle(Tone.quiet)
    }
}
