import MaximusKit
import SwiftUI

/// The download that speech needs, at the page about the microphone. Settings has the same one.
struct HearingBox: View {
    let model: SetupModel
    @Environment(\.controlActiveState) private var activity

    var body: some View {
        if let files = model.host.hearing, let words = model.hearing {
            // A container that stays when its content changes, or the change would go unnoticed below.
            VStack(spacing: 0) {
                if let fraction = words.fraction { progress(fraction, words, files) } else {
                    Notice(words.kind.notice, words.text) {
                        if let more = words.more { Text(more).words(12.5).foregroundStyle(Tone.quiet) }
                        if let button = words.button {
                            HStack {
                                SetupButton(button.title, icon: "arrow.down.circle", kind: .hot) { files.press(button.press) }
                                if words.canWait { SetupButton("Later") { model.leaveHearing() } }
                            }
                            Text("You find this in Settings too, at any time.").words(12.5).foregroundStyle(Tone.quiet)
                        }
                    }
                }
            }
            .onChange(of: words.spoken) {
                // Settings can be open too, and one of them is enough.
                if activity == .key { AccessibilityNotification.Announcement(words.spoken).post() }
            }
        }
    }

    /// Pause is not where Download was, so that a double click does not pause it at once.
    private func progress(_ fraction: Double, _ words: HearingWords, _ files: any HearingFilesLoading) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 12) {
                ProgressView(value: fraction) { Text(words.text).words(13.5).monospacedDigit() }.tint(Tone.hot)
                if let button = words.button { SetupButton(button.title, icon: "pause") { files.press(button.press) } }
            }
            Text(["You can go on with setup or close this window meanwhile.", words.more].compactMap(\.self).joined(separator: " ")).words(12.5).foregroundStyle(Tone.quiet)
        }
        .padding(12).frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.box, in: .rect(cornerRadius: 10))
    }
}

extension HearingWords.Kind {
    fileprivate var notice: NoticeKind {
        switch self {
        case .plain: .plain
        case .good: .good
        case .care: .care
        }
    }
}
