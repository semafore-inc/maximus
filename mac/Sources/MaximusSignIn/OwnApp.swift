import Foundation
import MaximusLink
import Observation

/// The person's own app on the platform, for them alone. Until somebody looks at it, it does nothing at all.
@MainActor @Observable public final class OwnApp {
    /// Nothing without a key.
    public private(set) var about: AppKey.About?
    /// The last thing that only the person can put right, in plain words.
    public private(set) var problem: String?
    /// For the bar: the key runs out soon. Once a day, and gone when the person has read it.
    public private(set) var notice: String?

    /// There is another key, or none any more, so a connection has to start anew.
    @ObservationIgnored public var onChange: () -> Void = {}
    /// The way into each session.
    @ObservationIgnored public private(set) var entry: AppEntry!

    @ObservationIgnored private let keys: any AppKeyKeeping
    @ObservationIgnored private let now: () -> Date
    @ObservationIgnored private var reminded: Date?

    public convenience init(keys: any AppKeyKeeping) { self.init(keys: keys, carrier: WebCarrier()) }

    init(keys: any AppKeyKeeping, carrier: any Carrying, waiting: HostedEntry.Waiting = .init(), now: @escaping () -> Date = { .now }) {
        (self.keys, self.now) = (keys, now)
        entry = AppEntry(keys: keys, carrier: carrier, waiting: waiting, onAnswer: { [weak self] problem in
            Task { @MainActor in self?.heard(problem) }
        })
    }

    /// Reads what is known about the key. Never makes macOS ask the person anything.
    public func look() {
        do { about = try keys.about() } catch { problem = AppProblem.noKeychain.words }
    }

    /// Whether the key can be used, and is kept.
    @discardableResult public func use(_ pasted: String, address: String, organisation: String) -> Bool {
        do {
            let key = try AppKey(pasted: pasted, address: address, organisation: organisation, now: now())
            try keys.save(key)
            changed(to: key.about)
            return true
        } catch {
            problem = (error as? AppKey.Unusable)?.words ?? AppProblem.noKeychain.words
            return false
        }
    }

    public func forget() {
        do {
            try keys.remove()
            changed(to: nil)
        } catch { problem = AppProblem.noKeychain.words }
    }

    private func changed(to about: AppKey.About?) {
        (self.about, problem, notice, reminded) = (about, nil, nil, nil)
        entry.startAnew()
        onChange()
    }

    /// How an attempt to open a session went.
    func heard(_ problem: AppProblem?) {
        guard let problem else {
            self.problem = nil
            return remind()
        }
        // The bar says the others, which are only for the moment.
        if problem.needsPerson { self.problem = problem.words }
    }

    public var warning: String? { about?.warning(at: now()) }

    /// Whoever never opens Settings hears it here.
    public func remind() {
        if about == nil { look() }
        let now = now()
        guard let warning, reminded.map({ now.timeIntervalSince($0) >= 86400 }) ?? true else { return }
        (notice, reminded) = (warning, now)
    }
    public func clearNotice() { notice = nil }

    /// Makes a key that this app takes, for 30 days, which is the longest that the platform allows.
    public static func command(organisation: String) -> String {
        "sema-app org-key create --org \(AppKey.organisation(organisation) ?? "ORG_ID") --app maximus --name maximus-mac "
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
