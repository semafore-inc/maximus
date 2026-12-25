import AppKit
import AuthenticationServices

/// The sign-in window of macOS. Maximus sees neither the page nor what is typed there, only the address at the end.
@MainActor public final class SystemPage: NSObject, SignInPage, ASWebAuthenticationPresentationContextProviding {
    private var session: ASWebAuthenticationSession?
    private var waiting: CheckedContinuation<URL, any Error>?
    /// So that the late end of one window is not taken for the end of the next.
    private var turn = 0

    public override init() {}

    public func open(_ page: URL, backTo scheme: String) async throws -> URL {
        close()
        let mine = turn
        return try await withCheckedThrowingContinuation { waiting in
            // Called on any thread, and not always after `cancel`.
            let done: @Sendable (URL?, (any Error)?) -> Void = { url, error in
                let isClosed = (error as? ASWebAuthenticationSessionError)?.code == .canceledLogin
                Task { @MainActor [weak self] in
                    guard let self, turn == mine else { return }
                    finish(url.map { .success($0) } ?? .failure(isClosed ? .cancelled : .noPage))
                }
            }
            let session = ASWebAuthenticationSession(url: page, callbackURLScheme: scheme, completionHandler: done)
            session.presentationContextProvider = self
            (self.session, self.waiting) = (session, waiting)
            if !session.start() { finish(.failure(.noPage)) }
        }
    }

    public func close() {
        session?.cancel()
        finish(.failure(.cancelled))
    }

    private func finish(_ result: Result<URL, ServiceProblem>) {
        turn += 1
        let last = waiting
        (session, waiting) = (nil, nil)
        last?.resume(with: result.mapError { $0 })
    }

    public func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        NSApp.keyWindow ?? NSApp.windows.first { $0.isVisible && $0.canBecomeKey } ?? NSWindow()
    }
}
