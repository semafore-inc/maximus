import MaximusKit
import SwiftUI

/// The person's lasting wishes, and below them what becomes of them.
struct InstructionsField: View {
    @Binding var text: String

    var body: some View {
        TextField("Custom instructions", text: $text, prompt: Text("Use British spelling."), axis: .vertical)
            .lineLimit(2...5)
        Text(Instructions.note(text))
            .font(.callout)
            .foregroundStyle(Instructions.excess(text) == 0 ? AnyShapeStyle(.secondary) : AnyShapeStyle(.red))
    }
}
