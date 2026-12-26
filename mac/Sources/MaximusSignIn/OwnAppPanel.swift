import AppKit
import SwiftUI

/// The key of the person's own app. A part of Settings.
public struct OwnAppPanel: View {
    let app: OwnApp
    @State private var address = ""
    @State private var organisation = ""
    @State private var name = "maximus"
    /// The person wants to replace a key that still works.
    @State private var isReplacing = false
    /// macOS may be asking them about the key.
    @State private var isLooking = false

    public init(app: OwnApp) { self.app = app }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let about = app.about { kept(about) }
            if app.about == nil || isReplacing { fields }
            ForEach(app.former, id: \.id) { former($0) }
            if let problem = app.problem ?? app.warning { line(problem, "exclamationmark.triangle") }
        }
        .onAppear { app.look() }
    }

    @ViewBuilder private func kept(_ about: AppKey.About) -> some View {
        line("The key for the app “\(about.app)” is in your Keychain. It runs out on \(about.day).", "key")
        quiet(about.whereWords)
        HStack {
            Button("Use another key…") { replace() }.disabled(isReplacing || isLooking)
            Button("Forget the key") { app.forget() }
        }
        if let command = about.revoking { quiet("To end it at Semafore as well: \(command)") }
    }

    /// Stays until the person says that they have seen it, because nothing else names the key.
    @ViewBuilder private func former(_ about: AppKey.About) -> some View {
        line(about.formerWords, "key.slash")
        HStack(alignment: .top) {
            if let command = about.revoking {
                Text(verbatim: command).font(.callout.monospaced()).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                Button("Copy") { Self.copy(command) }.accessibilityLabel("Copy the command that ends the last key")
            }
            Button("Done") { app.hasSeen(about) }.accessibilityLabel("Do not show the last key any more")
        }
    }

    @ViewBuilder private var fields: some View {
        TextField("Address of the platform", text: $address, prompt: Text(verbatim: "api.example.com"))
        TextField("ID of your organisation", text: $organisation, prompt: Text(verbatim: "org_…"))
        TextField("Name of the app", text: $name, prompt: Text(verbatim: "maximus"))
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

    private var command: String { OwnApp.command(organisation: organisation, app: name) }

    private func replace() {
        isLooking = true
        Task {
            if let about = await app.place() { (address, organisation, name) = (about.address, about.organisation, about.app) }
            (isLooking, isReplacing) = (false, true)
        }
    }

    private func paste(_ found: [String]) {
        let board = NSPasteboard.general, count = board.changeCount
        guard app.use(found.first ?? "", address: address, organisation: organisation) else { return }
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
}
