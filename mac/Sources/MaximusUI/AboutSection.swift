import AppKit
import MaximusKit
import SwiftUI

/// Which revisions are in play: this copy, and what the server said. "Copy" gives all of it as text.
struct AboutSection: View {
    let about: About
    @State private var copied = false

    var body: some View {
        ForEach(about.app) { LabeledContent($0.name, value: $0.value) }
        ForEach(about.server) { LabeledContent($0.name, value: $0.value) }
        ForEach(about.notes, id: \.self) { note in
            Label(note, systemImage: "exclamationmark.triangle").fixedSize(horizontal: false, vertical: true)
        }
        LabeledContent("All of this as text") {
            Button(copied ? "Copied" : "Copy") {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(about.summary, forType: .string)
                copied = true
            }
            .accessibilityLabel("Copy the revisions as text")
        }
        Text("The server says its part when Maximus connects. None of it is a key or an address.")
            .font(.callout).foregroundStyle(.secondary)
    }
}
