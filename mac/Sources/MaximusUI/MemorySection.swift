import MaximusKit
import SwiftUI

/// Every line that Maximus remembers for good, as it is in the file, and how to take it out.
struct MemorySection: View {
    let memory: Memory
    /// After each change: the names that the core has for the lines that are gone.
    let changed: ([String]) -> Void
    @State private var asksToDelete = false

    var body: some View {
        Section("Memory") {
            Toggle("Remember what you ask it to", isOn: Binding(get: { memory.isOn }, set: { turn(on: $0) }))
            Text(Self.note).font(.callout).foregroundStyle(.secondary)
            if let problem = memory.problem {
                Text(problem).font(.callout).foregroundStyle(.red)
            }
            ForEach(memory.lines, id: \.self) { line in
                HStack(alignment: .firstTextBaseline) {
                    // All of it, because half of a line can say something else.
                    Text(verbatim: line).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                    Spacer()
                    Button("Delete") { tell(memory.remove(line)) }
                        .accessibilityLabel(Text(verbatim: "Delete: \(line)"))
                }
            }
            if !memory.lines.isEmpty || memory.problem != nil {
                Button("Delete all", role: .destructive) { asksToDelete = true }
                    .confirmationDialog("Delete everything that Maximus remembers?", isPresented: $asksToDelete) {
                        Button("Delete all", role: .destructive) { tell(memory.removeAll()) }
                    } message: {
                        Text("You cannot take this back.")
                    }
            }
        }
    }

    static let note =
        "Say or type “remember that Mom is Mama in WhatsApp”. The list is in a file on this Mac that only you can read. It goes to your "
        + "server with each connection, and from there to the model that it uses, so keep passwords out of it."

    private func turn(on: Bool) {
        memory.turn(on: on)
        changed([])
    }

    private func tell(_ gone: [String]?) {
        if let gone { changed(gone) }
    }
}
