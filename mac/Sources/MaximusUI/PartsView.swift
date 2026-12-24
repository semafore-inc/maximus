import SwiftUI

/// Shows a long content one part at a time, each in a scroll view, so that no part takes long to lay out: Stop waits for that.
struct PartsView<Content: View>: View {
    let count: Int
    let height: CGFloat
    /// What it is a part of, for VoiceOver.
    let name: String
    /// False while someone writes in the bar's field, who moves the cursor with the same keys.
    var hasKeys = true
    /// Called once the end of the last part was in view.
    var onEnd: () -> Void = {}
    @ViewBuilder let content: (Int) -> Content

    private struct Place: Hashable {
        var part = 0
        var startsAtEnd = false
        /// Makes the scroll view a new one, so that it starts where it should.
        var turn = 0
    }
    @State private var place = Place()
    @State private var sawEnd = false
    @Environment(\.textScale) private var scale

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    content(place.part)
                    Color.clear.frame(height: 1).background(GeometryReader {
                        Color.clear.preference(key: EndKey.self, value: End(part: place.part, at: $0.frame(in: .named("parts")).maxY))
                    })
                }
            }
            .defaultScrollAnchor(place.startsAtEnd ? .bottom : .top)
            .coordinateSpace(name: "parts")
            .frame(maxHeight: height).fixedSize(horizontal: false, vertical: true)
            // With several parts, the buttons stay where they are.
            .frame(height: count > 1 ? height : nil, alignment: .top)
            .id(place)
            .onPreferenceChange(EndKey.self) { end in MainActor.assumeIsolated { saw(end) } }
            if count > 1 || !sawEnd { buttons }
        }
    }

    private func saw(_ end: End) {
        guard !sawEnd, end.part == count - 1, end.at > 0, end.at <= height + 4 else { return }
        sawEnd = true
        onEnd()
    }

    private func go(to part: Int, atEnd: Bool = false) { place = Place(part: part, startsAtEnd: atEnd, turn: place.turn + 1) }

    private func key(_ key: KeyEquivalent) -> KeyboardShortcut? { hasKeys ? KeyboardShortcut(key, modifiers: .command) : nil }

    private var buttons: some View {
        HStack(spacing: 6) {
            if count > 1 {
                Button { go(to: place.part - 1) } label: { Image(systemName: "chevron.left") }
                    .buttonStyle(PillButton(iconOnly: true)).keyboardShortcut(key("["))
                    .disabled(place.part == 0).opacity(place.part == 0 ? 0.5 : 1)
                    .help("Previous part. Command and [").accessibilityLabel("Previous part of \(name)")
                Text("Part \(place.part + 1) of \(count)").sized(11).monospacedDigit().fixedSize()
                Button { go(to: place.part + 1) } label: { Image(systemName: "chevron.right") }
                    .buttonStyle(PillButton(iconOnly: true)).keyboardShortcut(key("]"))
                    .disabled(place.part == count - 1).opacity(place.part == count - 1 ? 0.5 : 1)
                    .help("Next part. Command and ]").accessibilityLabel("Next part of \(name)")
            }
            if !sawEnd {
                Button { go(to: count - 1, atEnd: true) } label: { Label("There is more. Go to the end", systemImage: "arrow.down") }
                    .buttonStyle(PillButton()).keyboardShortcut(key(.downArrow)).help("Command and Down")
            }
        }
    }
}

/// Where the end of a part is. The part is named, so that an old one is never taken for the last one.
private struct End: Equatable {
    var part = -1
    var at: CGFloat = 0
}

private struct EndKey: PreferenceKey {
    static let defaultValue = End()
    static func reduce(value: inout End, nextValue: () -> End) {
        let next = nextValue()
        if next.part >= 0 { value = next }
    }
}
