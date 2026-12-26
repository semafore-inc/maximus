import MaximusKit
import SwiftUI

/// The download that speech needs, in Settings. Setup has the same one.
struct HearingSection: View {
    let files: (any HearingFilesLoading)?
    var isInUse = true
    @Environment(\.controlActiveState) private var activity

    var body: some View {
        if let files, let words = HearingWords(files.state, isInUse: isInUse) {
            Section(HeardHere.name) {
                VStack(alignment: .leading, spacing: 8) {
                    if let fraction = words.fraction {
                        HStack {
                            ProgressView(value: fraction) { Text(words.text).monospacedDigit() }
                            button(words, files)
                        }
                        more(words)
                    } else {
                        Label { Text(words.text) } icon: { Image(systemName: words.kind.icon) }
                            .fixedSize(horizontal: false, vertical: true)
                        more(words)
                        button(words, files)
                    }
                }
                .onChange(of: words.spoken) {
                    // Setup can be open too, and one of them is enough.
                    if activity == .key { AccessibilityNotification.Announcement(words.spoken).post() }
                }
            }
        }
    }

    @ViewBuilder private func more(_ words: HearingWords) -> some View {
        if let more = words.more { Text(more).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
    }

    @ViewBuilder private func button(_ words: HearingWords, _ files: any HearingFilesLoading) -> some View {
        if let button = words.button { Button(button.title) { files.press(button.press) } }
    }
}

extension HearingWords.Kind {
    fileprivate var icon: String {
        switch self {
        case .plain: "waveform"
        case .good: "checkmark.circle"
        case .care: "exclamationmark.triangle"
        }
    }
}
