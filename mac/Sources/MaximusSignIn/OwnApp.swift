import Foundation
import MaximusLink
import Observation

/// The person's own app on the platform, for them alone. Until somebody looks at it, it does nothing at all.
@MainActor @Observable public final class OwnApp {
    /// Nothing without a key.
    public private(set) var about: AppKey.About?
    /// Keys that were here and still work, until the person has seen how to end them.
    public private(set) var former: [AppKey.About] = []
    /// The last thing that only the person can put right, in plain words.
    public private(set) var problem: String?
    /// For the bar: the key runs out soon. Once a day, and gone when the person has read it.
    public private(set) var notice: String?

    /// There is another key, or none any more, so a connection has to start anew.
    @ObservationIgnored public var onChange: () -> Void = {}
    /// The way into each session.
    @ObservationIgnored public private(set) var entry: AppEntry!

    @ObservationIgnored private let keys: any AppKeyKeeping
    @ObservationIgnored private let formerKeys: any FormerKeeping
    @ObservationIgnored private let now: () -> Date
    /// Whether `problem` is about a key that was just pasted. A session of the old key does not solve that.
    @ObservationIgnored private var isAboutPaste = false

    public convenience init(keys: any AppKeyKeeping, former: any FormerKeeping) { self.init(keys: keys, former: former, carrier: WebCarrier()) }

    init(
        keys: any AppKeyKeeping, former: any FormerKeeping = MemoryFormerKeys(), carrier: any Carrying, waiting: HostedEntry.Waiting = .init(),
        now: @escaping () -> Date = { .now }
    ) {
        (self.keys, formerKeys, self.now) = (keys, former, now)
        entry = AppEntry(keys: keys, carrier: carrier, waiting: waiting, onAnswer: { [weak self] turn, problem in
            Task { @MainActor in
                // It may be about a key that the person has replaced meanwhile.
                if let self, self.entry.turn == turn { self.heard(problem) }
            }
        })
    }

    /// Reads what is known about the key. Never makes macOS ask the person anything.
    public func look() {
        do {
            about = try keys.about()
            note(about)
        } catch { problem = AppProblem.noKeychain.words }
    }

    /// Where the key that is there belongs, for a new one. Only from what is locked up with the key: another program could
    /// change the rest, and the next key would go to its address. macOS may ask the person, and
    /// waits for the answer. So this is never done on the main thread, where it would hold up Stop.
    func place() async -> AppKey.About? {
        let keys = keys
        return await Task.detached { try? keys.key()?.about }.value
    }

    /// Whether the key can be used, and is kept.
    @discardableResult public func use(_ pasted: String, address: String, organisation: String) -> Bool {
        let old = try? keys.about()
        do {
            let key = try AppKey(pasted: pasted, address: address, organisation: organisation, now: now())
            note(old)
            try keys.save(key)
            changed(to: key.about)
            return true
        } catch {
            // The old key may be gone, if only the new one could not be kept.
            if !(error is AppKey.Unusable) { look() }
            (problem, isAboutPaste) = ((error as? AppKey.Unusable)?.words ?? Self.words(for: error, ifItStays: .newKeyStays), true)
            return false
        }
    }

    public func forget() {
        let old = try? keys.about()
        do {
            note(old)
            try keys.remove()
            changed(to: nil)
        } catch { problem = Self.words(for: error, ifItStays: .keyStays) }
    }

    private static func words(for error: any Error, ifItStays stays: AppProblem) -> String {
        (error is KeychainEntry.Stays ? stays : .noKeychain).words
    }

    /// Writes down what names the key as long as it is here. Its entry in the Keychain can go away without Maximus.
    private func note(_ key: AppKey.About?) {
        let known = formerKeys.load().filter { $0.ends > now() }
        let isNew = key.map { key in !known.contains { $0.id == key.id } } ?? false
        formerKeys.save(known + (isNew ? [key].compactMap(\.self) : []))
        former = formerKeys.load().filter { $0.id != about?.id }
    }

    /// The person has seen how to end it.
    func hasSeen(_ old: AppKey.About) {
        formerKeys.save(formerKeys.load().filter { $0.id != old.id })
        look()
    }

    private func changed(to about: AppKey.About?) {
        (self.about, problem, notice) = (about, nil, nil)
        formerKeys.reminded = nil
        isAboutPaste = false
        note(about)
        entry.startAnew()
        onChange()
    }

    /// How an attempt to open a session went.
    func heard(_ problem: AppProblem?) {
        guard let problem else {
            if !isAboutPaste { self.problem = nil }
            return remind()
        }
        // The bar says the others, which are only for the moment.
        if problem.needsPerson { (self.problem, isAboutPaste) = (problem.words, false) }
    }

    public var warning: String? { about?.warning(at: now()) }

    /// Whoever never opens Settings hears it here.
    public func remind() {
        if about == nil { look() }
        let now = now()
        guard let warning, formerKeys.reminded.map({ now.timeIntervalSince($0) >= 86400 }) ?? true else { return }
        notice = warning
        formerKeys.reminded = now
    }
    public func clearNotice() { notice = nil }

    /// Makes a key that this app takes, for 30 days, which is the longest that the platform allows.
    public static func command(organisation: String, app: String = "maximus") -> String {
        let app = app.trimmingCharacters(in: .whitespacesAndNewlines)
        return "sema-app org-key create --org \(AppKey.organisation(organisation) ?? "ORG_ID") --app \(AppKey.isName(app) ? app : "APP_NAME") "
            + "--name maximus-mac "
            + "--scopes sessions:mint --ttl-seconds 2592000 --output json | pbcopy"
    }

    /// For pictures and tests: it reaches no platform and no Keychain.
    public static func pretend(endsIn days: Double? = nil, problem: String? = nil) -> OwnApp {
        let keys = MemoryAppKeys(), start = Date(timeIntervalSince1970: 1_790_000_000)
        if let days, let token = try? ServerToken("svc_made-up") {
            let about = AppKey.About(
                address: "https://api.example.com", organisation: "org_1", app: "maximus", id: "key_1", ends: start.addingTimeInterval(days * 86400))
            keys.save(AppKey(about: about, token: token))
        }
        let app = OwnApp(keys: keys, carrier: NoPlatform(), now: { start })
        app.look()
        app.problem = problem
        return app
    }
    private struct NoPlatform: Carrying {
        struct Nobody: Error {}
        func carry(_ request: URLRequest) async throws -> Carried { throw Nobody() }
    }
}
