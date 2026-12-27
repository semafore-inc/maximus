import MaximusKit
import SwiftUI

/// When Maximus may look. Going on from here is the answer, and nothing is sent all the time without it.
struct ViewChoice: View {
    @Bindable var model: SetupModel
    private var host: any SetupHost { model.host }

    private var place: String {
        switch host.settings.destination {
        case .semafore, .ownApp, .server: host.settings.destination.name
        case .notChosen, .thisMac: "your server"
        }
    }

    var body: some View {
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
}

/// What pointing looks like, as soon as Maximus may see the screen. It is drawn here, and nothing on the screen is touched.
struct PointingPicture: View {
    @Environment(\.setupScale) private var scale

    var body: some View {
        HStack(spacing: 18) {
            Text("Save").words(13, .medium).padding(.horizontal, 16).padding(.vertical, 6)
                .background(Tone.page, in: .rect(cornerRadius: 7))
                .overlay { RoundedRectangle(cornerRadius: 7).strokeBorder(Tone.line) }
                .padding(7)
                .overlay { RoundedRectangle(cornerRadius: 12).strokeBorder(Tone.hot, lineWidth: 3) }
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text("This is how Maximus points").words(14, .semibold)
                Text("It marks what it means on your screen, like the button here. A mark changes nothing in your apps.").words(13).foregroundStyle(Tone.quiet)
            }
        }
        .padding(12).frame(maxWidth: .infinity, alignment: .leading).background(Tone.box, in: .rect(cornerRadius: 10))
        .accessibilityElement(children: .combine)
    }
}

/// The apps that Maximus does not see. The list is in Settings.
struct HiddenLine: View {
    let names: [String]

    var body: some View {
        Text(
            (names.isEmpty ? "No app is hidden from Maximus yet." : "Hidden from Maximus already: \(names.joined(separator: ", ")).")
                + " You can hide more in Settings, such as banking, health and messages. A hidden app is cut out before a picture leaves your Mac."
        )
        .words(13).foregroundStyle(Tone.quiet)
    }
}

struct StopPoints: View {
    let escapeWorksEverywhere: Bool

    var body: some View {
        Text("How to stop it").words(15, .semibold).accessibilityAddTraits(.isHeader)
        Text(StopWords.intro).words(13.5)
        ForEach(StopWords.points(escapeWorksEverywhere: escapeWorksEverywhere), id: \.title) { Point($0.icon, $0.title, $0.text) }
    }
}

/// One step, drawn inside this window after a press. The pointer of the Mac is not used and no app is touched.
struct ClickTry: View {
    let model: SetupModel

    var body: some View {
        Text("See one step").words(15, .semibold).accessibilityAddTraits(.isHeader)
        VStack(alignment: .leading, spacing: 8) {
            ChoiceRow(kind: .tick, title: "A box for practice", isOn: model.hasShownClick, isAvailable: false) {}
            if model.hasShownClick {
                Text("Maximus ticked it. A real step looks the same: the pointer goes there, the bar says what Maximus does, and Stop or two presses on Escape end it. This one was only drawn in this window. Nothing on your Mac was touched.")
                    .words(13).foregroundStyle(Tone.quiet)
            } else {
                Text("A harmless try, inside this window only. Nothing on your Mac is touched.").words(13).foregroundStyle(Tone.quiet)
                SetupButton("Show me one step", icon: "cursorarrow.click") {
                    model.showClick()
                    AccessibilityNotification.Announcement("Maximus ticked the box for practice.").post()
                }
            }
        }
        .padding(12).frame(maxWidth: .infinity, alignment: .leading).background(Tone.box, in: .rect(cornerRadius: 10))
    }
}

/// Under the last step, so it says what a first request would lack.
struct Closing: View {
    let model: SetupModel
    private var host: any SetupHost { model.host }

    var body: some View {
        Text("Your first request").words(15, .semibold).accessibilityAddTraits(.isHeader)
        if model.hasServerEdits {
            Notice(.care, "You changed where Maximus runs, but did not press Continue there. It does not count yet.") {
                SetupButton("Go back to it") { model.go(to: .connect) }
            }
        }
        if host.settings.destination == .notChosen || !host.canConnect {
            Notice(.care, host.canConnect
                ? "Nobody is chosen yet to do the thinking. Maximus can do nothing before that." : "This copy of Maximus was made without the connection to a server, so it cannot do anything for you yet.") {
                if host.canConnect { SetupButton("Choose where it runs", kind: .hot) { model.go(to: .connect) } }
            }
        } else if model.states[.screen] != .allowed {
            Notice(.care, "Maximus cannot see your screen yet, and without that it can do nothing for you.") {
                SetupButton("Go to that step", kind: .hot) { model.go(to: .screen) }
            }
        } else {
            Text(model.canSpeak
                ? "Just say what you need, or click in the bar at the top of your screen and type it. For example: “What is on my screen?”"
                : "Click in the bar at the top of your screen, type what you need and press Return. For example: “What is on my screen?”").words()
        }
        HStack {
            SetupButton("Open Settings", icon: "gearshape") { host.openSettings() }
            Text("Hidden apps, the shortcut for the bar and everything else are there.").words(13).foregroundStyle(Tone.quiet)
        }
    }
}
