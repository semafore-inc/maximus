import MaximusKit
import MaximusLink

/// Everything that can go wrong between a key and a session of the person's own app, as they hear it.
enum AppProblem: Error, Sendable, Equatable, CaseIterable {
    case noKey, noKeychain, keyOver, keyRefused, notAllowed, noApp, elsewhere, mistake, tooFast, tryAgain, noAnswer
    /// macOS keeps the old entry, which belongs to another build of Maximus.
    case keyStays, newKeyStays
    /// The platform says that waiting does not help.
    case paused, suspended, startFailed
    /// Many grants, and no session that lasted.
    case neverStays

    var words: String {
        switch self {
        case .noKey: "There is no key for your app at Semafore yet. Paste one in Settings, at “Maximus runs on”."
        case .noKeychain: "macOS did not let Maximus use its key for your app. Unlock your Keychain. If that does not help, paste the key again in Settings, or a new one."
        case .keyStays: "macOS did not let Maximus remove the key. Unlock your Keychain and try again. If that does not help, open the app Keychain Access and delete “Maximus key for your app at Semafore”."
        case .newKeyStays: "macOS did not let Maximus replace the key that is there. Open the app Keychain Access, delete “Maximus key for your app at Semafore”, and press Paste again. The new key is still on the clipboard."
        case .paused: "Your app at Semafore is paused. Let it go on there, and then press Retry."
        case .suspended: "Semafore has suspended your app. Look there for the reason, and then press Retry."
        case .startFailed: "Your app at Semafore could not start. Look at its logs there, and then press Retry."
        case .keyOver: "The key for your app at Semafore has run out. Make a new one in Settings, at “Maximus runs on”."
        case .keyRefused: "Semafore does not take the key for your app any more. Somebody revoked it, or its owner left. Make a new one in Settings."
        case .notAllowed: "The key for your app at Semafore may not open a session now. Look at the app and the key at Semafore."
        case .noApp: "Semafore does not find your app with this key. Look at the address and the organisation in Settings, and whether the app is still there."
        case .elsewhere: "The address of the platform leads to another one. Enter that one in Settings."
        case .mistake: "Semafore gave an answer that this version of Maximus does not understand. Please look for an update."
        case .tooFast: "Semafore has too much to do for your app, so Maximus waits a little"
        case .tryAgain: "Semafore is not ready at the moment"
        case .noAnswer: "Semafore does not answer"
        case .neverStays: "Maximus lost the connection many times in a row. Try again when you need it."
        }
    }

    /// Whether it tries again by itself, or waits for the person.
    var event: WireEvent {
        switch self {
        case .tooFast, .tryAgain, .noAnswer: .lost(words)
        default: .refused(words)
        }
    }
    var needsPerson: Bool { if case .refused = event { true } else { false } }
}
