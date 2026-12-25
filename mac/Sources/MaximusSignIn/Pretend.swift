import Foundation

extension Account {
    /// For pictures and tests: it reaches no service, no page and no Keychain.
    public static func pretend(_ state: State = .signedOut, problem: String? = nil, devices: [SignedInDevice]? = nil) -> Account {
        let account = Account(service: HostedService("https://sign-in.example.com")!, keys: MemoryKeys(hasKey: state == .signedIn), page: NoPage(), carrier: NoCarrier())
        account.show(state, problem: problem, devices: devices)
        return account
    }

    private final class NoPage: SignInPage {
        func open(_ page: URL, backTo scheme: String) async throws -> URL { throw ServiceProblem.noPage }
        func close() {}
    }
    private struct NoCarrier: Carrying {
        struct Nobody: Error {}
        func carry(_ request: URLRequest) async throws -> (status: Int, body: Data) { throw Nobody() }
    }
}
