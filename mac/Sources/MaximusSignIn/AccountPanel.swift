import SwiftUI

/// Signing in, the person's devices, signing out and deleting everything. A part of Settings.
public struct AccountPanel: View {
    let account: Account
    @State private var isDeleting = false

    public init(account: Account) { self.account = account }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            switch account.state {
            case .signedOut: signedOut
            case .signingIn: signingIn
            case .signedIn: signedIn
            }
            if let problem = account.problem { line(problem, "exclamationmark.triangle") }
            if let note = account.note { line(note, "info.circle") }
        }
        .task(id: account.state) {
            account.look()
            if account.state == .signedIn, account.devices == nil { await account.readDevices() }
        }
    }

    @ViewBuilder private var signedOut: some View {
        Button("Sign in…") { Task { await account.signIn() } }
        Text(Account.promise).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
    }

    private var signingIn: some View {
        HStack(spacing: 8) {
            ProgressView().controlSize(.small).accessibilityHidden(true)
            Text("Finish signing in in the window that opened")
            Spacer()
            Button("Cancel") { account.cancel() }.disabled(account.isBusy)
        }
    }

    @ViewBuilder private var signedIn: some View {
        line("This Mac is signed in", "checkmark.circle")
        if let devices = account.devices {
            Text("Your Macs").font(.headline).accessibilityAddTraits(.isHeader)
            ForEach(devices) { device in row(device) }
        } else {
            Button("Show my Macs") { Task { await account.readDevices() } }
        }
        HStack {
            Button("Sign out") { Task { await account.signOut() } }
            Button("Delete everything…", role: .destructive) { isDeleting = true }
        }
        .disabled(account.isBusy)
        .confirmationDialog("Delete your account at the service?", isPresented: $isDeleting) {
            Button("Delete everything", role: .destructive) { Task { await account.deleteEverything() } }
            Button("Keep it", role: .cancel) {}
        } message: {
            Text("The service forgets you and signs out all your Macs at once. This cannot be undone. Only the time you used in the last days is kept a little longer, for the daily limit.")
        }
    }

    private func row(_ device: SignedInDevice) -> some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text(device.isThis ? "This Mac" : "Another Mac")
                Text("Signed in \(Self.day(device.since)), last used \(Self.day(device.used))").font(.callout).foregroundStyle(.secondary)
            }
            .accessibilityElement(children: .combine)
            Spacer()
            if !device.isThis {
                Button("Remove") { Task { await account.remove(device) } }
                    .disabled(account.isBusy)
                    .accessibilityLabel("Remove the Mac that signed in \(Self.day(device.since))")
            }
        }
    }

    private func line(_ words: String, _ icon: String) -> some View {
        Label(words, systemImage: icon).fixedSize(horizontal: false, vertical: true)
    }

    private static func day(_ date: Date) -> String { date.formatted(date: .abbreviated, time: .shortened) }
}

extension Account {
    public static let promise = "macOS opens the sign-in page in a window of its own. Maximus never sees your password. It keeps a key in this Mac that nobody can copy."
}
