import SwiftUI

/// Shows a long content one part at a time, each in a scroll view, so that no part takes long to lay out: Stop waits for that.
struct PartsView<Content: View>: View {
    let count: Int
    let height: CGFloat
    /// What it is a part of, for VoiceOver.
    let name: String
    /// False while someone writes in the bar's field, who moves the cursor with the same keys.
    var hasKeys = true
    @ViewBuilder let content: (Int) -> Content

    @State private var chosen = 0
    /// The text can get shorter while it is shown.
    private var part: Int { min(chosen, count - 1) }
    @Environment(\.textScale) private var scale

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ScrollView {
                content(part)
            }
            .frame(maxHeight: height).fixedSize(horizontal: false, vertical: true)
            // With several parts, the buttons stay where they are.
            .frame(height: count > 1 ? height : nil, alignment: .top)
            // Another part starts at its beginning.
            .id(part)
            if count > 1 { buttons }
        }
    }

    private func key(_ key: KeyEquivalent) -> KeyboardShortcut? { hasKeys ? KeyboardShortcut(key, modifiers: .command) : nil }

    private var buttons: some View {
        HStack(spacing: 6) {
            Button { chosen = part - 1 } label: { Image(systemName: "chevron.left") }
                .buttonStyle(PillButton(iconOnly: true)).keyboardShortcut(key("["))
                .disabled(part == 0).opacity(part == 0 ? 0.5 : 1)
                .help("Previous part. Command and [").accessibilityLabel("Previous part of \(name)")
            Text("Part \(part + 1) of \(count)").sized(11).monospacedDigit().fixedSize()
            Button { chosen = part + 1 } label: { Image(systemName: "chevron.right") }
                .buttonStyle(PillButton(iconOnly: true)).keyboardShortcut(key("]"))
                .disabled(part == count - 1).opacity(part == count - 1 ? 0.5 : 1)
                .help("Next part. Command and ]").accessibilityLabel("Next part of \(name)")
        }
    }
}
