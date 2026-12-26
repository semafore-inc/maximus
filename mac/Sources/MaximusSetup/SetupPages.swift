import MaximusKit
import MaximusSignIn
import SwiftUI

struct SetupPage: View {
    @Bindable var model: SetupModel
    /// The open apps, once the person asked for the list.
    @State private var others: [FoundApp]?
    private var host: any SetupHost { model.host }

    var body: some View {
        switch model.step {
        case .welcome: welcome
        case .screen, .accessibility, .microphone: if let permission = model.step.permission { PermissionPage(model: model, permission: permission) }
        case .data: data
        case .stop: StopPage(model: model)
        case .server: ServerPage(model: model)
        case .hiddenApps: hiddenApps
        case .view: view
        case .firstTask: FirstTaskPage(model: model)
        }
    }

    @ViewBuilder private var welcome: some View {
        if model.mustMove {
            Notice(.care, "Maximus is still inside its download. Quit it, drag it into your Applications folder, and open it from there. Otherwise macOS forgets what you allow, and Maximus cannot update itself.")
        }
        Text("Tell Maximus what you need, by talking or typing. It looks at your screen and does the clicking and typing for you.").words()
        Point("hand.raised", "You stay in charge", "Your own mouse and keyboard always come first. You can stop it at any moment.")
        Point("questionmark.bubble", "It asks before it matters", "Sending, buying, sharing and deleting wait for your yes.")
        Point("key", "Passwords are left to you", "It neither looks nor types where a password goes.")
        Text("This takes about three minutes. You can leave out anything and come back later: open the Maximus menu at the top of the screen and choose “Set up again”.")
            .words(13).foregroundStyle(Tone.quiet)
        TextSizeRow(host: host)
    }

    @ViewBuilder private var data: some View {
        Text("Maximus needs a server, which is the computer that does the thinking. You choose which one in a moment. This goes there, and nowhere else:").words()
        Point("rectangle.on.rectangle", "Pictures of your screen", "While it works on something you asked for, or all the time while it is open. You choose that in a moment.")
        Point("mic", "What you say", "Only while the bar says “Mic on”. You turn the microphone on and off.")
        Point("keyboard", "What you type to Maximus", "Your requests and your answers.")
        Point("cursorarrow.rays", "What happens meanwhile", "Where your pointer is, whether a step worked, and when you stop it or step in.")
        Text("This is never sent").words(15, .semibold).accessibilityAddTraits(.isHeader)
        Point("eye.slash", "Apps you hide", "They are cut out before a picture leaves your Mac.")
        Point("key", "Password fields", host.permissions.state(.accessibility) == .allowed
            ? "Maximus stops looking and listening as soon as you are in one."
            : "Maximus stops looking and listening when you are in one. Without Clicking allowed, it does not notice this in every app.")
        Text("The bar always shows whether Maximus is looking or listening, and where that goes. Maximus does not save pictures or sound on your Mac. If you use somebody else's server, ask them how long they keep things.")
            .words(13).foregroundStyle(Tone.quiet)
        if let looks = model.looksForUpdates {
            ChoiceRow(
                kind: .tick, title: "Look for a new version once a day",
                text: "Maximus asks GitHub, where it is published. Nothing about you or your work is sent. Nothing is installed until you say so.",
                isOn: looks
            ) { model.lookForUpdates(!looks) }
        }
    }

    private var place: String {
        switch host.settings.destination {
        case .semafore, .ownApp, .server: host.settings.destination.name
        case .notChosen, .thisMac: "your server"
        }
    }

    @ViewBuilder private var view: some View {
        if model.isQuestion {
            Text("New in Maximus: it can see your screen all the time, and not only while it works on a request. Nothing changes unless you choose it here.").words()
        }
        VStack(alignment: .leading, spacing: 2) {
            ChoiceRow(
                kind: .one, title: "All the time while Maximus is open",
                text: "Pictures of your screen go to \(place) before, between and during your requests. So Maximus knows what you mean at once, also when you ask about something that just happened.",
                isOn: model.looksAlways
            ) { model.looksAlways = true }
            ChoiceRow(
                kind: .one, title: "Only while it works on a request",
                text: "Maximus begins to look when you ask for something, and stops when that is over.", isOn: !model.looksAlways
            ) { model.looksAlways = false }
        }
        .padding(6).background(Tone.box, in: .rect(cornerRadius: 10))
        if model.looksAlways {
            Notice(.care, "Everything on your main display can be in these pictures, such as messages and names of other people. Apps you hide are cut out, and Maximus does not look while you are in a password field.")
            Point("eye", "The bar always says so", "It shows that your screen is sent, and where to, also while it is minimised.")
            Point("pause.circle", "It ends when you want", "Press Pause on the bar or quit Maximus. It also ends when you lock your Mac or let it sleep, and goes on when you are back.")
            Point("rectangle.on.rectangle", "It does nothing by itself", "A picture never starts a task. A screen on which nothing changes sends nothing.")
            if [.semafore, .ownApp].contains(host.settings.destination) {
                Text("Maximus then stays connected to Semafore. The time that it is connected counts, whether or not you ask for something.").words(13)
            }
        }
        Text("You can change this in Settings at any time.").words(13).foregroundStyle(Tone.quiet)
    }

    @ViewBuilder private var hiddenApps: some View {
        Text("Maximus does not see, read or use the apps that are ticked here.").words()
        if model.apps.isEmpty {
            Notice(.plain, "There is no password manager here that Maximus knows. You can add any other app.")
        } else {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(model.apps) { app in
                    ChoiceRow(kind: .tick, title: app.name, isOn: app.isHidden) { model.hide(app.id, !app.isHidden) }
                }
            }
            .padding(6).background(Tone.box, in: .rect(cornerRadius: 10))
        }
        if let others {
            VStack(alignment: .leading, spacing: 0) {
                Text("Open apps").words(13, .semibold).padding(.leading, 10).accessibilityAddTraits(.isHeader)
                ForEach(others.filter { app in !model.apps.contains { $0.id == app.id } }) { app in
                    ChoiceRow(kind: .tick, title: app.name, isOn: false) { model.add(app) }
                }
            }
            .padding(6).background(Tone.box, in: .rect(cornerRadius: 10))
        } else {
            SetupButton("Hide another open app...", icon: "plus") { others = model.finder.open() }
        }
        Text("Banking, health and messages are good ones to hide too. A website in your browser cannot be hidden by itself, only the whole browser. You can change this list in Settings.")
            .words(13).foregroundStyle(Tone.quiet)
    }
}

private struct TextSizeRow: View {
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

    var body: some View {
        Text(why).words()
        status
        Text("Without it").words(15, .semibold).accessibilityAddTraits(.isHeader)
        Text(without).words(13.5).foregroundStyle(Tone.quiet)
    }

    private var why: String {
        switch permission {
        case .screen: "To help, Maximus has to see the buttons and text in your apps. You choose later when it may look. macOS calls this “Screen Recording”, but Maximus does not save a recording."
        case .accessibility: "This lets Maximus press buttons and type for you, and read the name of a button before it presses it. macOS calls this “Accessibility”."
        case .microphone: "This lets you speak instead of typing. Maximus listens only while the bar says “Mic on”."
        }
    }

    private var without: String {
        switch permission {
        case .screen: "Maximus cannot help in your apps. The practice window still works."
        case .accessibility: "Maximus can still explain and point at things. You do the clicking."
        case .microphone: "You type what you want. Everything else is the same."
        }
    }

    private var list: String { permission.systemName }

    @ViewBuilder private var status: some View {
        switch model.advice(for: permission) {
        case .allowed: Notice(.good, "Allowed. You can take it back at any time in System Settings, under Privacy & Security.")
        case .ask:
            Notice(.plain, permission == .microphone ? "macOS will ask you. Choose “Allow”." : "macOS will ask you and open System Settings. Turn on the switch next to Maximus there. You may have to enter your Mac's password.") {
                SetupButton("Allow...", kind: .hot) { model.ask(permission) }
            }
        case .turnOn:
            Notice(.plain, permission == .microphone ? "Waiting for your answer to macOS." : "Turn on the switch next to Maximus in System Settings. This page notices it by itself.") { openSettings }
            if permission == .accessibility { stuck }
        case .turnOnAndReopen:
            Notice(.plain, "Turn on the switch next to Maximus in System Settings. macOS often tells Maximus only after it was opened again. You come back to this page.") {
                HStack {
                    openSettings
                    SetupButton("Reopen Maximus", icon: "arrow.clockwise") { model.reopen() }
                }
            }
            stuck
        case .refused:
            Notice(.care, "You said no, and macOS does not ask twice. That is fine. If you change your mind, turn on Maximus in System Settings, under \(list).") { openSettings }
        case .takenBack:
            Notice(.care, "This was on and is off now. If that was not on purpose, turn on Maximus in System Settings, under \(list).") {
                HStack {
                    openSettings
                    if permission == .screen { SetupButton("Reopen Maximus", icon: "arrow.clockwise") { model.reopen() } }
                }
            }
            stuck
        }
    }

    private var openSettings: some View {
        SetupButton("Open System Settings", icon: "gear", kind: .hot) { model.host.permissions.openSettings(permission) }
    }

    private var stuck: some View {
        Text("Is Maximus not in that list? Add it with the plus button. Is the switch on, but nothing changes here? Remove Maximus with the minus button first, and then add it again.")
            .words(13).foregroundStyle(Tone.quiet)
    }
}

private struct StopPage: View {
    let model: SetupModel
    private var host: any SetupHost { model.host }

    var body: some View {
        Text("You can always interrupt Maximus, at once. This works without the internet too.").words()
        Point("stop.circle", "Press Stop in the bar", "This ends the task. The bar is at the top of your screen.")
        Point("escape", "Press Escape twice, quickly", host.permissions.state(.accessibility) == .allowed ? "This ends the task too, in any app." : "This ends the task too. In other apps, it works once Clicking is allowed.")
        Point("cursorarrow.motionlines", "Just use your mouse or keyboard", "Maximus pauses and lets you go first. The task is not ended.")
        exercise
        Text("How to show and hide the bar").words(15, .semibold).accessibilityAddTraits(.isHeader)
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Shortcut.choices) { choice in
                ChoiceRow(kind: .one, title: choice.words, isOn: host.settings.shortcut == choice) { host.change { $0.shortcut = choice } }
            }
        }
        .padding(6).background(Tone.box, in: .rect(cornerRadius: 10))
        if let problem = host.shortcutProblem { Notice(.care, problem) }
    }

    @ViewBuilder private var exercise: some View {
        if !model.canPractise {
            Notice(.plain, "The practice window is off while Maximus uses your real screen. Turn that off in Settings to practise.")
        } else {
            switch model.stopTry {
            case .ready:
                Notice(.plain, "Try it once. A made-up task starts in a practice window. Stop it before it is finished.") {
                    SetupButton("Start the practice task", icon: "play.fill", kind: .hot) { model.tryStop() }
                }
            case .running: Notice(.plain, "It is working. Now press Stop in the bar at the top of the screen, or press Escape twice.")
            case .missed:
                Notice(.plain, "It was finished before you stopped it. Try again, you have about ten seconds.") {
                    SetupButton("Start again", icon: "play.fill", kind: .hot) { model.tryStop() }
                }
            case .done: Notice(.good, "You stopped it. That is all there is to it.")
            }
        }
    }
}

private struct ServerPage: View {
    @Bindable var model: SetupModel
    @Environment(\.setupScale) private var scale

    var body: some View {
        Text("The server sees your screen, so choose one you trust.").words()
        VStack(alignment: .leading, spacing: 2) {
            ForEach(model.serverChoices) { choice in
                ChoiceRow(kind: .one, title: title(choice), text: text(choice), isOn: model.choice == choice) {
                    model.choice = choice
                }
            }
        }
        .padding(6).background(Tone.box, in: .rect(cornerRadius: 10))
        if model.choice == .mine {
            field("Address") { TextField("Address", text: $model.address, prompt: Text(verbatim: "maximus.example.com")) }
            if model.host.takesToken {
                field("Token") { SecureField("Token", text: $model.token, prompt: Text("The secret word that your server asks for")) }
                Text("The token is kept in your Mac's Keychain and only ever goes to this server. Leave it empty to keep the saved one.").words(12.5).foregroundStyle(Tone.quiet)
            }
        }
        if model.choice == .semafore, let account = model.host.account { SignInNotice(account: account) }
        if let problem = model.serverProblem { Notice(.care, problem) }
        // Only for the server that is saved, and not for one that is being chosen here.
        if model.serverProblem == nil, !model.hasServerEdits, let state = model.host.connection {
            Notice(state.look, state.words)
        }
        if !model.host.canConnect {
            Notice(.plain, "This version of Maximus cannot connect to a server yet. Your choice is saved for later. The practice window works without one.")
        }
    }

    private func field(_ name: String, @ViewBuilder _ content: () -> some View) -> some View {
        HStack {
            Text(name).words(13).frame(width: 64 * scale, alignment: .leading).accessibilityHidden(true)
            content().textFieldStyle(.roundedBorder).font(.system(size: 13 * scale)).labelsHidden()
        }
    }

    private func title(_ choice: ServerChoice) -> String {
        switch choice {
        case .later: "Decide later"
        case .mac: "On this Mac"
        case .mine: "On a server of my own"
        case .semafore: "At Semafore"
        case .ownApp: "In your own app at Semafore"
        }
    }
    private func text(_ choice: ServerChoice) -> String {
        switch choice {
        case .later: "You can use the practice window. Nothing is sent anywhere."
        case .mac: "For people who run the Maximus server on this Mac. Your screen, voice and requests go to that server. If it uses a hosted model, they go on to that service."
        case .mine: "Your screen, voice and requests go to an address that you enter."
        case .semafore: "Semafore, the company behind Maximus, runs it for you. Your screen, voice and requests go there. You need to sign in."
        case .ownApp: "Your screen, voice and requests go to the app that you have deployed. Its key is in Settings."
        }
    }
}

/// Signing in. The person can also go on without it, and sign in later in Settings.
private struct SignInNotice: View {
    let account: Account

    var body: some View {
        Group {
            switch account.state {
            case .signedOut:
                Notice(account.problem == nil ? .plain : .care, account.problem ?? Account.promise + " You can also do this later in Settings.") {
                    SetupButton("Sign in…", icon: "person.crop.circle", kind: .main) { Task { await account.signIn() } }
                }
            case .signingIn:
                Notice(.plain, "Finish signing in in the window that opened.") {
                    if !account.isBusy { SetupButton("Cancel") { account.cancel() } }
                }
            case .signedIn: Notice(.good, "This Mac is signed in. Settings shows your Macs, and lets you sign out.")
            }
        }
        .onAppear { account.look() }
    }
}

extension LinkState {
    fileprivate var look: Notice<EmptyView>.Kind {
        switch self {
        case .connected, .moving, .resting: .good
        case .none, .connecting, .waiting: .plain
        case .tryingAgain, .refused: .care
        }
    }
}

private struct FirstTaskPage: View {
    let model: SetupModel
    private var host: any SetupHost { model.host }

    var body: some View {
        exercise
        Text("How it is set up").words(15, .semibold).accessibilityAddTraits(.isHeader)
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Permission.allCases) { line(name($0), model.states[$0] == .allowed ? "Allowed" : "Not allowed", model.states[$0] == .allowed) }
            line("Where it runs", place, host.settings.destination != .notChosen && (host.connection ?? .connected).isReady)
            line("Hidden apps", host.settings.hiddenApps.isEmpty ? "None" : "\(host.settings.hiddenApps.count)", !host.settings.hiddenApps.isEmpty)
        }
        .padding(12).frame(maxWidth: .infinity, alignment: .leading).background(Tone.box, in: .rect(cornerRadius: 10))
        if model.canPractise {
            Text(host.canConnect
                ? "For now, Maximus stays in its practice window. To use it in your own apps, open Settings and turn on “Use my real screen, microphone and input”."
                : "This version works in the practice window only, because it cannot connect to a server yet. If you are curious, Settings has a page to try your real screen, microphone and input one by one.")
                .words(13.5)
        }
        if model.hasServerEdits {
            Notice(.care, "You changed where Maximus runs, but did not press Continue there. It does not count yet.") {
                SetupButton("Go back to it") { model.go(to: .server) }
            }
        }
        SetupButton("Open Settings", icon: "gearshape") { host.openSettings() }
    }

    @ViewBuilder private var exercise: some View {
        if !model.canPractise {
            Notice(.plain, "Maximus is already using your real screen, so there is nothing to practise.")
        } else {
            switch model.firstTry {
            case .ready, .missed:
                Text("Open the practice window. Then click in the bar at the top of the screen, type “Turn this into a bar chart” and press Return.").words()
                HStack {
                    SetupButton("Open the practice window", kind: .hot) { host.openPractice() }
                    SetupButton("Play it for me") { model.playFirstTask() }
                }
                Text("Everything in that window is made up. No real app is touched, and nothing is sent.").words(13).foregroundStyle(Tone.quiet)
            case .running: Notice(.plain, "Watch the practice window. Maximus is working.")
            case .done: Notice(.good, "Done. That was your first task.")
            }
        }
    }

    private func name(_ permission: Permission) -> String { SetupStep(permission).name }

    private var place: String {
        guard let state = host.connection else { return server }
        return "\(server): \(state.words)"
    }
    private var server: String {
        switch host.settings.destination {
        case .notChosen: "Not decided"
        case .server(let address): address
        case .thisMac: "This Mac"
        case .semafore: "Semafore"
        case .ownApp: "Your app at Semafore"
        }
    }

    private func line(_ name: String, _ value: String, _ isSet: Bool) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Image(systemName: isSet ? "checkmark.circle.fill" : "minus.circle").words(13).foregroundStyle(isSet ? Tone.good : Tone.quiet).accessibilityHidden(true)
            Text(name).words(13)
            Spacer()
            Text(value).words(13).foregroundStyle(Tone.quiet)
        }
        .accessibilityElement(children: .combine)
    }
}
