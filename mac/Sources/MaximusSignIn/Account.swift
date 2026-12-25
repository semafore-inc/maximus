import Foundation
import Observation

/// The person's sign-in at the hosted Maximus. Nothing here is needed for the practice window or for their own server, and
/// until somebody looks at it, it does nothing at all.
@MainActor @Observable public final class Account {
    public enum State: Sendable, Equatable { case signedOut, signingIn, signedIn }

    public private(set) var state = State.signedOut
    /// The last thing that went wrong, in plain words.
    public private(set) var problem: String?
    /// Something that is good to know.
    public private(set) var note: String?
    /// Nothing until they were read.
    public private(set) var devices: [SignedInDevice]?
    /// Whether the service is being asked for something.
    public private(set) var isBusy = false

    /// The person signed in or out, so a connection has to start anew.
    @ObservationIgnored public var onChange: () -> Void = {}
    /// The way into each session.
    @ObservationIgnored public private(set) var entry: HostedEntry!

    @ObservationIgnored private let client: ServiceClient
    @ObservationIgnored private let keys: any KeyKeeping
    @ObservationIgnored private let page: any SignInPage
    /// Counts the sign-ins, so that one that was given up changes nothing any more.
    @ObservationIgnored private var attempt = 0
    /// The service does not know the key any more. The key may still be there, if the Keychain did not let go of it.
    @ObservationIgnored private var isOver = false

    public convenience init(service: HostedService, keys: any KeyKeeping, page: any SignInPage, carrier: any Carrying = WebCarrier()) {
        self.init(client: ServiceClient(service: service, carrier: carrier), keys: keys, page: page)
    }

    init(client: ServiceClient, keys: any KeyKeeping, page: any SignInPage, waiting: HostedEntry.Waiting = .init()) {
        (self.client, self.keys, self.page) = (client, keys, page)
        entry = HostedEntry(client: client, keys: keys, waiting: waiting) { [weak self] problem in
            Task { @MainActor in self?.heard(problem) }
        }
    }

    /// Whether this Mac has a key. Asks neither the person nor the service.
    public func look() {
        guard state != .signingIn, !isBusy else { return }
        do { state = try !isOver && keys.hasKey() ? .signedIn : .signedOut } catch { problem = ServiceProblem.noKey.words }
    }

    func show(_ state: State, problem: String?, devices: [SignedInDevice]?) {
        (self.state, self.problem, self.devices) = (state, problem, devices)
    }

    // MARK: In

    public func signIn() async {
        look()
        guard state == .signedOut, !isBusy else { return }
        (state, problem, note) = (.signingIn, nil, nil)
        attempt += 1
        let mine = attempt
        do {
            let key = try fromKeychain { try keys.make() }
            let sign = try BrowserSignIn(await client.invitation(), at: client.service, for: key.device)
            // Given up while the service was asked.
            guard attempt == mine else { return }
            let code = try sign.code(from: await page.open(sign.page, backTo: sign.scheme))
            guard attempt == mine else { return }
            // From here on it is too late to go back: the service may know this Mac already.
            isBusy = true
            defer { isBusy = false }
            do {
                try await client.signIn(code: code, verifier: sign.verifier, key: key)
                try fromKeychain { try keys.keep(key) }
            } catch {
                // The service may have it in its list all the same, and there is room for a few Macs only.
                if [.noAnswer, .noKey].contains(error as? ServiceProblem) { try? await client.remove(device: key.device, key) }
                throw error
            }
            entry.startAnew()
            (state, devices, isOver) = (.signedIn, nil, false)
            onChange()
        } catch {
            guard attempt == mine else { return }
            // A key that the service does not know is of no use.
            try? keys.remove()
            state = .signedOut
            tell(error)
        }
    }

    public func cancel() {
        guard state == .signingIn, !isBusy else { return }
        attempt += 1
        state = .signedOut
        // Some keys are in the Keychain as soon as they are made.
        try? keys.remove()
        page.close()
    }

    // MARK: Devices

    public func readDevices() async { await work { [client] in self.devices = try await client.devices(self.key()) } }

    public func remove(_ device: SignedInDevice) async {
        guard !device.isThis else { return await signOut() }
        await work { [client] in
            // Somebody else may have taken it out already, which is just as good.
            do { try await client.remove(device: device.id, self.key()) } catch ServiceProblem.mistake("no_such_device") {}
            self.devices = self.devices?.filter { $0.id != device.id }
        }
    }

    // MARK: Out

    /// Always works on this Mac, also without the service, and with a key that cannot be used any more.
    public func signOut() async {
        await work { [client, keys] in
            var isTold = true
            do {
                let key = try self.key()
                try await client.remove(device: key.device, key)
            } catch {
                isTold = [.signInAgain, .mistake("no_such_device")].contains(error as? ServiceProblem)
            }
            try self.fromKeychain { try keys.remove() }
            self.leave()
            if !isTold {
                self.note = "This Mac is signed out. The service could not be told, so its list shows this Mac until the sign-in runs out."
            }
        }
    }

    /// Only the service can do this, so the key stays if it cannot be reached.
    public func deleteEverything() async {
        await work { [client, keys] in
            try await client.deleteEverything(self.key())
            try self.fromKeychain { try keys.remove() }
            self.leave()
            self.note = "Your account at the service is deleted, and all your Macs are signed out."
        }
    }

    private func leave() {
        entry.startAnew()
        (state, devices) = (.signedOut, nil)
        onChange()
    }

    // MARK: Helpers

    /// One thing at a time.
    private func work(_ what: @MainActor () async throws -> Void) async {
        guard state == .signedIn, !isBusy else { return }
        (isBusy, problem, note) = (true, nil, nil)
        defer { isBusy = false }
        do { try await what() } catch { tell(error) }
    }

    private func key() throws -> any DeviceKey {
        guard let key = try fromKeychain({ try keys.key() }) else { throw ServiceProblem.signInAgain }
        return key
    }

    private func fromKeychain<Value>(_ ask: () throws -> Value) throws -> Value {
        do { return try ask() } catch { throw ServiceProblem.noKey }
    }

    private func tell(_ error: any Error) {
        // Nobody waits for the answer any more, such as after Settings was closed.
        if error is CancellationError { return }
        let found = error as? ServiceProblem ?? .noAnswer
        if found == .signInAgain { return end() }
        problem = found.words
    }

    /// From a connection that found no way in. What it says is shown there.
    private func heard(_ problem: ServiceProblem) {
        guard problem == .signInAgain, state == .signedIn, !isBusy else { return }
        end()
    }

    /// The service does not know this key any more, so it is of no use.
    private func end() {
        try? keys.remove()
        entry.startAnew()
        (state, devices, isOver) = (.signedOut, nil, true)
        problem = "Your sign-in has ended. Please sign in again."
    }
}
