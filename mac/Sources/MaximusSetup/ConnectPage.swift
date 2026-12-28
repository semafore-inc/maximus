import MaximusKit
import MaximusLink
import MaximusSignIn
import SwiftUI

/// The first step: who does the thinking, and what goes there. Nothing is sent before a server is chosen here and Continue is
/// pressed.
struct ConnectPage: View {
    @Bindable var model: SetupModel
    @Environment(\.setupScale) private var scale
    private var host: any SetupHost { model.host }

    var body: some View {
        if model.mustMove {
            Notice(.care, "Maximus is still inside its download. Quit it, drag it into your Applications folder, and open it from there. Otherwise macOS forgets what you allow, and Maximus cannot update itself.")
        }
        Text("Tell Maximus what you need, by talking or typing. It looks at your screen and does the clicking and typing for you. For that it needs an AI model, which does the thinking and sees your screen. Choose where it runs.").words()
        VStack(alignment: .leading, spacing: 2) {
            ForEach(model.serverChoices) { choice in
                ChoiceRow(kind: .one, title: choice.title, text: choice.text(sent: host.heardHere.everythingSentFirst, isInside: host.local != nil), isOn: model.choice == choice) {
                    model.choice = choice
                }
            }
        }
        .padding(6).background(Tone.box, in: .rect(cornerRadius: 10))
        if model.choice == .mac, let local = host.local { ModelBox(model: model, local: local) }
        if model.choice == .mine {
            field("Address") { TextField("Address", text: $model.address, prompt: Text(verbatim: "maximus.example.com")) }
            if host.takesToken {
                field("Token") { SecureField("Token", text: $model.token, prompt: Text("The secret word that your server asks for")) }
                Text("The token is kept in your Mac's Keychain and only ever goes to this server. Leave it empty to keep the saved one.").words(12.5).foregroundStyle(Tone.quiet)
            }
        }
        if model.choice == .semafore, let account = host.account { SignInNotice(account: account) }
        // Only for the server that is saved, and not for one that is being chosen here.
        if model.serverProblem == nil, !model.hasServerEdits, let state = host.connection {
            Notice(state.look, state.words)
        }
        if !host.canConnect {
            Notice(.plain, "This version of Maximus cannot connect to a server yet. Your choice is saved for later.")
        }
        sent
        if let looks = model.looksForUpdates {
            ChoiceRow(
                kind: .tick, title: "Look for a new version once a day",
                text: "Maximus asks GitHub, where it is published. Nothing about you or your work is sent. Nothing is installed until you say so.",
                isOn: looks
            ) { model.lookForUpdates(!looks) }
        }
        Text("You can leave out any step and come back later: open the Maximus menu at the top of the screen and choose “Set up again”.")
            .words(13).foregroundStyle(Tone.quiet)
        TextSizeRow(host: host)
    }

    @ViewBuilder private var sent: some View {
        let words = model.dataWords
        Text("What is sent").words(15, .semibold).accessibilityAddTraits(.isHeader)
        Text(words.intro).words(13.5)
        // First, because it is what a person cannot see for themselves.
        Point("arrow.triangle.branch", words.onwardTitle, words.onward)
        Point("rectangle.on.rectangle", "Pictures of your screen", "Not before you allow it at the next step. There you also choose when.")
        Point("mic", host.heardHere.sentTitle, "Not before you allow the microphone. " + host.heardHere.sentText)
        Point("keyboard", "What you type, and what happens meanwhile", "Your requests and answers, where your pointer is, whether a step worked, and when you stop it or step in.")
        Text(words.kept.joined(separator: " ")).words(13).foregroundStyle(Tone.quiet)
    }

    private func field(_ name: String, @ViewBuilder _ content: () -> some View) -> some View {
        HStack {
            Text(name).words(13).frame(width: 64 * scale, alignment: .leading).accessibilityHidden(true)
            content().textFieldStyle(.roundedBorder).font(.system(size: 13 * scale)).labelsHidden()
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
