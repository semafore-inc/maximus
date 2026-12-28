import MaximusKit
import MaximusLink

/// What setup says about where pictures, sound and words go. The Mac can only promise what the Mac does. What a server does
/// with them is said as the server's own word, or as something that depends on the server.
struct DataWords: Equatable {
    let intro: String
    let onwardTitle: String
    let onward: String
    /// What stays on this Mac, and what nobody here can promise.
    let kept: [String]

    init(passedOn: PassedOn, here: HeardHere, seesPasswordFields: Bool) {
        let all = "pictures of your screen, what you say, what you type, and what happens meanwhile."
        let place = if case .model = passedOn { "the model" } else { "the server that you choose" }
        intro = "This goes from your Mac to \(place): \(all)"
        switch passedOn {
        case .model(let model):
            onwardTitle = model.place == Destination.thisMac.name ? "The model runs on this Mac" : "The model runs at \(model.place)"
            onward =
                switch model {
                case .hosted: "Maximus only uses services there that promise not to keep your pictures and requests, and not to train models with them. It cannot check that from your Mac."
                case .own(let own) where own.isOnThisMac: "Your requests and pictures go to that program. What it does with them is up to it."
                case .own: "Your requests and pictures go to that server. What happens to them there is up to whoever runs it."
                }
        case .notSaid:
            onwardTitle = "From there, it depends on the server"
            onward =
                "A server that runs its own model keeps them. A server that uses a hosted model sends your requests and pictures of your screen on to that service. If the server says which one, Maximus names it here and in the bar."
        case .nowhere:
            onwardTitle = "This server says that it passes nothing on"
            onward = "It says that pictures and requests stay with it. Maximus cannot check that from your Mac."
        case .service(let name):
            onwardTitle = "This server uses a hosted model"
            onward =
                "It says that your requests and pictures of your screen go on to \(name). What happens to them there is up to that service, and Maximus cannot see it."
        }
        kept =
            (here.keepsSound ? ["The sound of your voice stays on your Mac. Only the text of what you say is sent."] : []) + [
                "Apps you hide are cut out before a picture leaves your Mac.",
                seesPasswordFields
                    ? "Maximus stops looking and listening as soon as you are in a password field."
                    : "Maximus stops looking and listening when you are in a password field. Without Clicking allowed, it does not notice this in every app.",
                "Maximus does not save pictures or sound on your Mac. How long a server or a hosted model keeps them is up to whoever runs it.",
            ]
    }
}

extension DataWords {
    /// What looking all the time means, with everyone who gets the pictures. It never says that they stay somewhere unless
    /// the server said so, and then as the server's word.
    static func always(to destination: Destination, passedOn: PassedOn) -> String {
        let place =
            switch destination {
            case .semafore, .server: destination.name
            case .notChosen, .thisMac: "your server"
            }
        let when = "before, between and during your requests."
        let sent =
            switch passedOn {
            case .model(let model) where model.place == Destination.thisMac.name: "Pictures of your screen go to the model on this Mac \(when)"
            case .model(let model): "Pictures of your screen go to \(model.place) \(when)"
            case .service(let name): "Pictures of your screen go to \(place), and from there to \(name), \(when)"
            case .nowhere: "Pictures of your screen go to \(place) \(when) This server says that it passes none of them on."
            case .notSaid: "Pictures of your screen go to \(place) \(when) If that server uses a hosted model, they go on to that service."
            }
        return "\(sent) So Maximus knows what you mean at once, also when you ask about something that just happened."
    }
}

/// How to interrupt Maximus. It is said before anything is shown or done.
enum StopWords {
    static let intro = "You can always interrupt Maximus, at once. This works without the internet too."

    static func points(escapeWorksEverywhere: Bool = true) -> [(icon: String, title: String, text: String)] {
        [
            ("stop.circle", "Press Stop in the bar", "This ends the task. The bar is at the top of your screen."),
            (
                "escape", "Press Escape twice, quickly",
                escapeWorksEverywhere ? "This ends the task too, in any app." : "This ends the task too. In other apps, it works once Clicking is allowed."
            ),
            ("cursorarrow.motionlines", "Just use your mouse or keyboard", "Maximus pauses and lets you go first. The task is not ended."),
        ]
    }
    static var points: [(icon: String, title: String, text: String)] { points() }
}

extension ServerChoice {
    var title: String {
        switch self {
        case .later: "Decide later"
        case .mac: "On this Mac"
        case .mine: "On a server of my own"
        case .semafore: "At Semafore"
        }
    }

    /// - Parameters:
    ///   - sent: all that goes to a server, at the beginning of a sentence.
    ///   - isInside: whether this app has a server of its own.
    func text(sent: String, isInside: Bool = false) -> String {
        let onward = "uses a hosted model, your requests and pictures of your screen go on to that service."
        return switch self {
        case .later: "Maximus does nothing until you have chosen. You can do that in Settings."
        case .mac where isInside: "Best for most people. You only need a key for the model. \(sent) go to that model."
        case .mac: "For people who run the Maximus server on this Mac. \(sent) go to that server. If it \(onward)"
        case .mine: "\(sent) go to an address that you enter. If that server \(onward)"
        case .semafore: "Semafore, the company behind Maximus, runs it for you. \(sent) go there. If its server \(onward) You need to sign in."
        }
    }
}
