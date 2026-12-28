import MaximusKit
import SwiftUI

/// Below the bar after a request that the server gave up: what was asked, what came of it if the bar cannot say it whole,
/// and the buttons that can work now.
struct UnfinishedRow: View {
    let unfinished: NotFinished
    /// The bar's own line has no room for it.
    let showsMessage: Bool
    /// False while someone writes in the bar's field.
    let hasKeys: Bool
    let take: (NextTry) -> Void
    let remove: () -> Void
    @Environment(\.textScale) private var scale

    var body: some View {
        let parts = TextParts.cut(unfinished.message)
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.bubble").sized(12).accessibilityLabel("Not finished")
            VStack(alignment: .leading, spacing: 6) {
                if showsMessage {
                    PartsView(count: parts.count, height: 330 * scale, name: "the message", hasKeys: hasKeys) { part in
                        Text(parts[part]).sized(13).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    }
                }
                Text("You asked: “\(unfinished.asked)”").sized(12).opacity(0.85).lineLimit(2).fixedSize(horizontal: false, vertical: true)
                    .help(unfinished.asked)
                HStack(spacing: 6) {
                    ForEach(unfinished.offers, id: \.self) { offer in
                        Button(offer.words) { take(offer) }
                            .buttonStyle(PillButton(kind: offer == unfinished.offers.first ? .hot : .plain))
                            // The field can only take the words back while it is empty.
                            .disabled(offer == .again && !unfinished.canSend && !hasKeys)
                            .help(unfinished.help(offer)).accessibilityHint(unfinished.help(offer))
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Button { remove() } label: { Image(systemName: "xmark").sized(9, .bold) }
                .buttonStyle(.plain).accessibilityLabel("Remove this message")
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 11).padding(.vertical, 8)
        .background(Look.ink, in: .rect(cornerRadius: 9))
        .overlay(RoundedRectangle(cornerRadius: 9).strokeBorder(.white.opacity(0.35)))
        // The background is dark in both modes.
        .environment(\.colorScheme, .dark)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Not finished")
        // Another request starts at its beginning.
        .id(unfinished.asked + unfinished.message)
    }
}
