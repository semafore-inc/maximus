import Foundation
import MaximusKit
import MaximusLink

/// Everything that can go wrong with the hosted service, as the person hears it.
public enum ServiceProblem: Error, Sendable, Equatable {
    /// This Mac is not signed in, or not any more.
    case signInAgain
    case signInFailed, notInvited, blocked, dailyLimit, tooFast, tryAgain, wrongTime
    /// The app did something that the service does not know. Only another version of the app can put it right.
    case mistake(String)
    case noAnswer
    /// macOS did not let Maximus use its key.
    case noKey
    /// The sign-in window could not be opened, or came back with something else.
    case noPage
    case cancelled
    /// The server is starting or full. It may say when to ask again, in seconds.
    case waiting(ServerWait, askAgain: Double?)
    /// Many grants, and no session that lasted.
    case neverStays

    /// Codes that this version does not know count as a mistake, unless the status says that it is only for the moment.
    init(code: String, status: Int) {
        self =
            switch code {
            case "sign_in_again": .signInAgain
            case "sign_in_failed": .signInFailed
            case "not_invited": .notInvited
            case "blocked": .blocked
            case "daily_limit": .dailyLimit
            case "too_fast": .tooFast
            case "try_again": .tryAgain
            case "wrong_time": .wrongTime
            default: status == 429 ? .tooFast : status >= 500 ? .tryAgain : .mistake(Self.plain(code))
            }
    }

    public var words: String {
        switch self {
        case .signInAgain: "Sign in to use Maximus at Semafore. Your sign-in is missing or has ended."
        case .signInFailed: "The sign-in did not work. Please try it again."
        case .notInvited: "This account is not invited yet. Sign in with the address that your invitation went to."
        case .blocked: "This account cannot use Maximus at Semafore. Please ask Semafore about it."
        case .dailyLimit: "Your time for today is used up. There is new time from \(Self.nextDay()). The practice window works without it."
        case .tooFast: "Too many attempts. Please wait a minute."
        case .tryAgain: "The service is not ready at the moment. Please try again soon."
        case .wrongTime: "The clock of this Mac is wrong. Turn on “Set time and date automatically” in System Settings, General, Date & Time."
        case .mistake(let code): "This version of Maximus does not fit the service any more (\(code)). Please look for an update."
        case .noAnswer: "The sign-in service does not answer. Is this Mac on the internet?"
        case .noKey: "macOS did not let Maximus use its sign-in key. Unlock your Keychain, or sign out and in again."
        case .noPage: "The sign-in page could not be used. Please try it again."
        case .cancelled: "You closed the sign-in window. Nothing has changed."
        case .waiting(let wait, _): wait.words
        case .neverStays: "Maximus lost the connection many times in a row. Perhaps another of your Macs is in use. Try again when you need it."
        }
    }

    /// What it means for a connection: whether it tries again by itself, or waits for the person.
    var event: WireEvent {
        switch self {
        case .tooFast: .lost("Too many attempts, so Maximus waits a little")
        case .tryAgain: .lost("The service is not ready at the moment")
        case .noAnswer: .lost("The sign-in service does not answer")
        case .waiting(let wait, let seconds): .waiting(wait, askAgain: seconds)
        case .signInAgain, .signInFailed, .notInvited, .blocked, .dailyLimit, .wrongTime, .mistake, .noKey, .noPage, .cancelled, .neverStays:
            .refused(words)
        }
    }

    /// The service counts days in UTC, and the person reads their own clock.
    static func nextDay(after now: Date = .now, in zone: TimeZone = .current, locale: Locale = .current) -> String {
        let next = Date(timeIntervalSince1970: (now.timeIntervalSince1970 / 86400).rounded(.down) * 86400 + 86400)
        var style = Date.FormatStyle(date: .omitted, time: .shortened, locale: locale)
        style.timeZone = zone
        return next.formatted(style)
    }

    /// It comes from outside and is shown.
    private static func plain(_ code: String) -> String {
        let isPlain = !code.isEmpty && code.count <= 40 && code.utf8.allSatisfy { $0 == 0x5F || (0x61...0x7A).contains($0) }
        return isPlain ? code : "unknown answer"
    }
}
