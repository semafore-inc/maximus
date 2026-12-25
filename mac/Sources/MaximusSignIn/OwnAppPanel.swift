import AppKit
import SwiftUI

/// The key of the person's own app. A part of Settings.
public struct OwnAppPanel: View {
    let app: OwnApp
    @State private var address = ""
    @State private var organisation = ""
    /// The person wants to replace a key that still works.
    @State private var isReplacing = false

    public init(app: OwnApp) { self.app = app }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let about = app.about { kept(about) }
            if app.about == nil || isReplacing || app.warning != nil { fields }
            if let problem = app.problem ?? app.warning { line(problem, "exclamationmark.triangle") }
        }
        .onAppear {
            app.look()
            if let about = app.about { (address, organisation) = (about.address, about.organisation) }
        }
    }

    @ViewBuilder private func kept(_ about: AppKey.About) -> some View {
        line("The key for the app “\(about.app)” is in your Keychain. It runs out on \(Self.day(about.ends)).", "key")
        HStack {
            Button("Use another key…") { isReplacing = true }.disabled(isReplacing || app.warning != nil)
            Button("Forget the key") { app.forget() }
        }
        quiet("To end it at Semafore as well: sema-app org-key revoke --org \(about.organisation) --key \(about.id)")
    }

    @ViewBuilder private var fields: some View {
        TextField("Address of the platform", text: $address, prompt: Text(verbatim: "api.example.com"))
        TextField("ID of your organisation", text: $organisation, prompt: Text(verbatim: "org_…"))
        quiet("1. Run this in Terminal. It makes a key that only opens sessions of this one app, for 30 days, and puts it on the clipboard.")
        HStack(alignment: .top) {
            Text(verbatim: command).font(.callout.monospaced()).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button("Copy") { Self.copy(command) }.accessibilityLabel("Copy the command")
        }
        HStack {
            quiet("2. Give the key to Maximus. It is not shown, and the clipboard is emptied.")
            Spacer(minLength: 0)
            // With this button, macOS knows that the person wants it and does not ask again.
            PasteButton(payloadType: String.self) { paste($0) }
                .disabled(address.isEmpty || organisation.isEmpty)
                .accessibilityLabel("Paste the key")
        }
    }

    private var command: String { OwnApp.command(organisation: organisation) }

    private func paste(_ found: [String]) {
        let board = NSPasteboard.general, count = board.changeCount
        guard let text = found.first, app.use(text, address: address, organisation: organisation) else { return }
        isReplacing = false
        if board.changeCount == count { board.clearContents() }
    }

    private static func copy(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    private func quiet(_ words: String) -> some View {
        Text(verbatim: words).font(.callout).foregroundStyle(.secondary).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
    }
    private func line(_ words: String, _ icon: String) -> some View {
        Label(words, systemImage: icon).fixedSize(horizontal: false, vertical: true)
    }
    private static func day(_ date: Date) -> String { date.formatted(date: .long, time: .omitted) }
}
