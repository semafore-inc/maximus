import MaximusKit
import SwiftUI

/// The bar: one field for typing and voice, the buttons for the state it is in, and a line that always says whether
/// the microphone is on and where the screen goes.
public struct BarView: View {
    @Bindable var model: AppModel
    @FocusState private var isTyping: Bool
    /// The question whose details are open. It stays so if the question goes away and comes back.
    @State private var openDetails: String?
    @Environment(\.textScale) private var scale
    @Environment(\.accessibilityReduceMotion) private var calm

    public init(model: AppModel) { self.model = model }

    private var session: Session { model.session }
    private var words: BarWords { session.words }

    public var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            VStack(spacing: 0) {
                mainRow
                Divider()
                statusRow
                if session.looking.isSentence { SendingRow(model: model).padding(.horizontal, 9).padding(.bottom, 5) }
                if let approval = session.approval {
                    let words = "\(approval.summary)\n\(approval.lines)"
                    Divider()
                    ApprovalCard(
                        approval: approval, changed: session.approvalChanged, canSayYes: session.canSayYes, hearsYes: session.hearsYes,
                        // Someone writing to Maximus may press Return to send it. That is not a yes.
                        keysAnswer: model.fieldText.isEmpty, fieldHasFocus: isTyping, showsDetails: openDetails == words, onDetails: { openDetails = $0 ? words : nil }
                    ) { model.answer(approval, yes: $0) }
                        // Another question starts with its details closed.
                        .id(words)
                }
            }
            .panelShape()
            .compositingGroup()
            .shadow(color: .black.opacity(0.22), radius: 7, y: 3)
            if let problem = session.problem { NoteRow(text: problem, icon: "exclamationmark.triangle", hasKeys: model.fieldText.isEmpty, remove: session.clearProblem) }
            if let missing = model.missing {
                NoteRow(
                    text: missing.words(for: model.permissions.appName), icon: "exclamationmark.triangle", hasKeys: model.fieldText.isEmpty,
                    help: missing.button.map { ($0, model.fixMissing) }, remove: model.clearMissing)
            }
            if let notice = model.notice { NoteRow(text: notice, icon: "key", hasKeys: false) { model.ownApp?.clearNotice() } }
            if let remembered = session.remembered {
                NoteRow(
                    text: remembered.words, icon: nil, hasKeys: model.fieldText.isEmpty, help: ("Undo", session.undoRemembered),
                    remove: session.clearRemembered)
            }
            if let words = session.unfinished {
                NoteRow(
                    text: session.reply.isEmpty ? "It did not work. Please have a look." : session.reply, icon: "exclamationmark.bubble",
                    hasKeys: model.fieldText.isEmpty, unfinished: words, askAgain: model.askAgain, remove: session.clearUnfinished)
            } else if !session.reply.isEmpty, session.approval == nil { NoteRow(text: session.reply, icon: nil, hasKeys: model.fieldText.isEmpty, remove: session.clearReply) }
            if !session.drawings.isEmpty { drawingsRow }
        }
        .frame(width: 400 * scale)
        .padding(10)
        .onChange(of: model.fieldRequests) { isTyping = true }
        // Return and Escape in the empty field answer the question.
        .onChange(of: model.reviewRequests) { isTyping = true }
        .onChange(of: words.state) { _, state in
            // The question itself is told below, with its lines.
            if session.approval == nil { announce(state == "Working" ? state : "\(state). \(words.headline)") }
        }
        // Also at the start, because a question opens a bar that was minimised.
        .onChange(of: session.approval, initial: true) { old, new in
            // Nobody has to hear the same words again because something else in the window changed.
            if let new, !session.canSayYes || old == new { announce("\(session.approvalChanged ? "This changed" : words.state). \(new.spoken)") }
        }
        .onChange(of: session.problem) { _, problem in announce(problem ?? "") }
        .onChange(of: model.missing) { _, missing in announce(missing?.words(for: model.permissions.appName) ?? "") }
        .onChange(of: model.notice) { _, notice in announce(notice ?? "") }
        .onChange(of: session.isPaused) { announce(session.looking.words) }
        .onChange(of: session.reply) { _, reply in announce(reply) }
        .onChange(of: session.remembered, initial: true) { _, remembered in announce(remembered?.words ?? "") }
        .onChange(of: session.notice) { _, notice in announce(notice) }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Maximus")
    }

    private func announce(_ text: String) {
        if !text.isEmpty { model.announce(text) }
    }

    private var mainRow: some View {
        HStack(spacing: 6) {
            Button { model.isMinimised = true } label: { Image(systemName: "xmark") }
                .buttonStyle(PillButton(iconOnly: true))
                .help("Minimise. The task keeps going")
                .accessibilityLabel("Minimise Maximus")
            Logo(size: 20 * scale)
                .help("Drag the bar to a top corner. Control, Option and the left or right arrow also move it")
            field
            ForEach(words.buttons, id: \.self) { button in barButton(button) }
        }
        .padding(.horizontal, 7).padding(.vertical, 5)
    }

    /// The field often has the keyboard while Maximus works. What is happening still has to show.
    /// The words only invite the person to write here.
    private var isInvitation: Bool { (session.bar == .idle || session.linkState == .resting) && session.notice.isEmpty && session.unfinished == nil }
    /// The end of these says what to do.
    private var isWaiting: Bool { if case .waiting = session.linkState, session.bar == .offline { true } else { false } }
    private var showsHeadline: Bool { !isTyping || words.state != "Ready" }

    private var field: some View {
        ZStack(alignment: .leading) {
            TextField("Ask Maximus", text: $model.fieldText, prompt: Text(showsHeadline ? "" : "Type to Maximus"))
                .textFieldStyle(.plain)
                .focused($isTyping)
                .onSubmit { if !model.isKeyHeld { model.submitField() } }
                .accessibilityLabel("Ask Maximus")
                .accessibilityHint(words.headline)
            if showsHeadline, model.fieldText.isEmpty {
                // The end of a long sentence matters most, so the start is what gets cut.
                Text(words.headline).lineLimit(isWaiting ? 2 : 1).truncationMode(session.transcript.isEmpty ? .tail : .head)
                    .fontWeight(isInvitation ? .regular : .semibold)
                    .foregroundStyle(isInvitation ? Look.quiet : .primary)
                    .minimumScaleFactor(0.8)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
        }
        .sized(13)
        .frame(maxWidth: .infinity, minHeight: 26 * scale)
    }

    @ViewBuilder private func barButton(_ button: BarButton) -> some View {
        let iconOnly = button == .talk || button == .mute || button == .settings
        Button { model.press(button) } label: {
            if iconOnly {
                Image(systemName: button == .mute ? "waveform" : button.icon)
            } else {
                Label(button.words, systemImage: button.icon).labelStyle(.titleAndIcon)
            }
        }
        .buttonStyle(PillButton(kind: kind(button), iconOnly: iconOnly))
        .disabled(button == .talk && hasNoVoice)
        .help(help(button))
        .accessibilityLabel(help(button))
    }

    private func kind(_ button: BarButton) -> PillButton.Kind {
        switch button {
        case .stop: .dark
        case .mute, .review, .retry, .restart: .hot
        default: .plain
        }
    }

    /// The server has said that nobody would hear it.
    private var hasNoVoice: Bool { !session.canHear && session.microphone != .on && session.microphone != .resting }

    private func help(_ button: BarButton) -> String {
        switch button {
        case .talk where hasNoVoice: Session.cannotHear
        case .talk: "Talk. The microphone stays on until you mute it"
        case .mute: "Mute the microphone"
        case .stop: "Stop. Escape twice does the same"
        case .review: "Review what Maximus wants to do"
        default: button.words
        }
    }

    private var statusRow: some View {
        HStack(spacing: 10) {
            if model.stopHint {
                Label("Press Escape again to stop", systemImage: "escape").fontWeight(.semibold)
            } else {
                Label(words.state, systemImage: words.icon).fontWeight(.semibold)
                    .symbolEffect(.pulse, isActive: session.bar == .working && !calm)
            }
            if let badge = session.linkState.badge(bar: session.bar) {
                Label(badge.words, systemImage: badge.icon).foregroundStyle(Look.quiet).fixedSize()
                    .help(session.linkState.words)
            }
            Spacer(minLength: 0)
            // While the microphone waits for a connection, its words say enough and need the room.
            if !session.looking.isSentence, session.shownMicrophone != .waiting || session.looking.isOn {
                Label(session.looking.words, systemImage: session.looking.icon)
                    .foregroundStyle(session.looking.isOn ? Look.hotText : Look.quiet).truncationMode(.middle)
            }
            // In every state, also the ones whose buttons leave no room for a mute button above.
            Button { model.toggleMicrophone() } label: {
                Label(session.voiceWords, systemImage: session.shownMicrophone.icon)
                    .foregroundStyle(session.microphone == .on ? Look.hotText : Look.quiet).fixedSize()
                    .contentShape(.rect)
            }
            .buttonStyle(.plain).disabled(hasNoVoice)
            .help(session.isVoiceOn ? help(.mute) : help(.talk))
            .accessibilityHint(session.isVoiceOn ? help(.mute) : help(.talk))
        }
        .sized(11).lineLimit(1).labelStyle(TightLabel())
        .padding(.horizontal, 9).padding(.vertical, 4)
        .accessibilityElement(children: .contain)
    }

    /// The way to remove drawings without a mouse.
    private var drawingsRow: some View {
        HStack(spacing: 6) {
            Menu("Drawings: \(session.drawings.count)") {
                ForEach(session.drawings) { drawing in
                    Button("Remove “\(drawing.words.isEmpty ? drawing.action.kind.rawValue : drawing.words)”") { session.remove(drawing: drawing.id) }
                }
            }
            .fixedSize()
            Button("Clear all") { session.clearDrawings() }
        }
        .controlSize(.small).padding(6).panelShape(radius: 9).frame(maxWidth: .infinity)
    }
}

/// Says all the time that the screen is sent, where to and for how long, or why not. The way to end it is right next to it.
struct SendingRow: View {
    let model: AppModel

    private var looking: Looking { model.session.looking }

    var body: some View {
        HStack(spacing: 8) {
            Label(looking.words, systemImage: looking.icon).labelStyle(TightLabel())
                .foregroundStyle(looking.isOn ? Look.hotText : Look.quiet).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            if model.session.isPaused {
                Button("Continue") { model.pauseScreen(false) }.help("Send the screen again")
                    .accessibilityLabel("Continue to send the screen")
            } else if model.session.canPause {
                Button("Pause") { model.pauseScreen(true) }.help("Send no picture of the screen until you continue")
                    .accessibilityLabel("Pause sending the screen")
            }
        }
        .buttonStyle(.plain).fontWeight(.semibold)
        .sized(11)
        .accessibilityElement(children: .contain)
    }
}

/// What stays of the bar while it is minimised, as long as the screen is sent or the microphone is on.
struct SendingStrip: View {
    let model: AppModel
    @Environment(\.textScale) private var scale

    var body: some View {
        HStack(spacing: 8) {
            Button { model.isMinimised = false } label: { Logo(size: 16 * scale) }
                .buttonStyle(.plain).help("Show the bar").accessibilityLabel("Show Maximus")
            if model.session.looking.isSentence {
                SendingRow(model: model)
            } else {
                Label(model.session.looking.words, systemImage: model.session.looking.icon).labelStyle(TightLabel()).sized(11)
                Spacer(minLength: 0)
            }
            if model.session.microphone == .on {
                Button { model.toggleMicrophone() } label: {
                    Label(model.session.voiceWords, systemImage: model.session.microphone.icon).labelStyle(TightLabel())
                        .sized(11).fontWeight(.semibold).foregroundStyle(Look.hotText).fixedSize().contentShape(.rect)
                }
                .buttonStyle(.plain).help("Mute the microphone").accessibilityLabel("Mute the microphone")
            }
        }
        .padding(.horizontal, 9).padding(.vertical, 5)
        .frame(width: 340 * scale)
        .panelShape()
        .padding(6)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Maximus, minimised")
    }
}

/// An answer or a problem, in white on dark under the bar.
private struct NoteRow: View {
    let text: String
    let icon: String?
    let hasKeys: Bool
    /// What the person had asked for, if this says that it was not finished.
    var unfinished: String?
    var askAgain: () -> Void = {}
    /// Leads to what puts it right.
    var help: (words: String, open: () -> Void)?
    let remove: () -> Void
    @Environment(\.textScale) private var scale

    var body: some View {
        let parts = TextParts.cut(text)
        HStack(alignment: .top, spacing: 8) {
            if let icon { Image(systemName: icon).sized(12).foregroundStyle(.white).accessibilityLabel(icon == "key" ? "Reminder" : "Problem") }
            VStack(alignment: .leading, spacing: 4) {
                if let unfinished {
                    Text("Not finished: “\(unfinished)”").sized(13, .semibold).lineLimit(2).fixedSize(horizontal: false, vertical: true).help(unfinished)
                }
                PartsView(count: parts.count, height: 330 * scale, name: "the message", hasKeys: hasKeys) { part in
                    Text(parts[part]).sized(13).foregroundStyle(.white).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                }
                if let help { Button(help.words, action: help.open).buttonStyle(PillButton(kind: .hot)).padding(.top, 2) }
                if unfinished != nil {
                    Button("Ask again", action: askAgain).buttonStyle(PillButton()).padding(.top, 2)
                        .disabled(!hasKeys)
                        .help("Puts your words back into the field. Nothing is sent before you press Return")
                }
            }
            .foregroundStyle(.white)
            Button { remove() } label: { Image(systemName: "xmark").sized(9, .bold).foregroundStyle(.white) }
                .buttonStyle(.plain).accessibilityLabel("Remove this message")
        }
        .padding(.horizontal, 11).padding(.vertical, 6)
        .background(Look.ink, in: .rect(cornerRadius: 9))
        .overlay(RoundedRectangle(cornerRadius: 9).strokeBorder(.white.opacity(0.35)))
        .frame(maxWidth: .infinity)
        // The background is dark in both modes.
        .environment(\.colorScheme, .dark)
        // Another message starts at its beginning.
        .id(text)
    }
}

struct TightLabel: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 4) {
            configuration.icon
            configuration.title
        }
    }
}

/// What will happen, in one sentence, and two ordinary buttons. There is no countdown. Maximus cannot press either one: the
/// core refuses its own windows, the input layer checks again, and the window drops events with Maximus's mark.
public struct ApprovalCard: View {
    let approval: Approval
    let changed: Bool
    let canSayYes: Bool
    /// The microphone is on, and this Mac understands a spoken answer.
    let hearsYes: Bool
    let keysAnswer: Bool
    /// The bar's field has the keyboard, and takes Return as a yes.
    let fieldHasFocus: Bool
    let onDetails: (Bool) -> Void
    let answer: (Bool) -> Void
    /// Everything that was read of the window. Nobody needs it for an answer.
    @State private var showsDetails: Bool
    @FocusState private var isOnYes: Bool
    @Environment(\.textScale) private var scale
    @Environment(\.controlActiveState) private var activity

    /// With No, Stop or Details in focus, Return must not say yes.
    private var returnIsYes: Bool { keysAnswer && (fieldHasFocus || isOnYes) }

    public init(
        approval: Approval, changed: Bool = false, canSayYes: Bool = true, hearsYes: Bool = false, keysAnswer: Bool = true, fieldHasFocus: Bool = true,
        showsDetails: Bool = false, onDetails: @escaping (Bool) -> Void = { _ in }, answer: @escaping (Bool) -> Void
    ) {
        self.approval = approval
        self.changed = changed
        self.canSayYes = canSayYes
        self.hearsYes = hearsYes
        self.keysAnswer = keysAnswer
        self.fieldHasFocus = fieldHasFocus
        _showsDetails = State(initialValue: showsDetails)
        self.onDetails = onDetails
        self.answer = answer
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(approval.summary).sized(14, .semibold).fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if changed {
                Label("This changed. Please look again.", systemImage: "exclamationmark.arrow.circlepath")
                    .sized(12, .semibold).labelStyle(TightLabel())
            }
            if !approval.lines.isEmpty { lines }
            HStack(spacing: 8) {
                Button("Yes") { answer(true) }.buttonStyle(PillButton(kind: .hot))
                    .keyboardShortcut(returnIsYes ? KeyboardShortcut(.return, modifiers: []) : nil).focused($isOnYes)
                    .help("Return").accessibilityLabel("Yes, go ahead")
                    .disabled(!canSayYes)
                // Escape is counted for the whole app in one place, and says no as well.
                Button("No") { answer(false) }.buttonStyle(PillButton(kind: .dark))
                    .help("Escape").accessibilityLabel("No, don't")
                // Without the keyboard, Return would go to the app that Maximus works in.
                if let hint = Self.hint(hearsYes: hearsYes, returnIsYes: returnIsYes && activity == .key) { Text(hint).sized(11).foregroundStyle(Look.quiet) }
                Spacer(minLength: 0)
                // Nothing was read for a line of the memory.
                if !approval.isAboutMemory { detailsButton }
            }
            if showsDetails, !approval.isAboutMemory { details }
        }
        .padding(11)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Maximus asks: \(approval.summary)")
    }

    private var detailsButton: some View {
        Button {
            showsDetails.toggle()
            onDetails(showsDetails)
        } label: {
            Label("Details", systemImage: showsDetails ? "chevron.up" : "chevron.down").labelStyle(TightLabel())
                .sized(11).foregroundStyle(Look.quiet).contentShape(.rect)
        }
        .buttonStyle(.plain).keyboardShortcut(keysAnswer ? KeyboardShortcut("i") : nil)
        .help("All that Maximus read of the window. Command and I")
        .accessibilityValue(showsDetails ? "Open" : "Closed")
    }

    static func hint(hearsYes: Bool, returnIsYes: Bool) -> String? {
        switch (hearsYes, returnIsYes) {
        case (true, true): "Say “yes” or press Return"
        case (true, false): "Say “yes” or “no”"
        case (false, true): "Return is yes, Escape is no"
        case (false, false): nil
        }
    }

    private var lines: some View {
        VStack(alignment: .leading, spacing: 3) {
            // In full. A total or a command must not end up behind something long.
            ForEach(Array(approval.lines.enumerated()), id: \.offset) { _, line in
                Text("\(Text(line.name).foregroundStyle(Look.quiet))  \(line.value)").fixedSize(horizontal: false, vertical: true)
            }
        }
        .sized(12)
    }

    private var details: some View {
        PartsView(count: approval.parts.count, height: 220 * scale, name: "the details", hasKeys: keysAnswer) { part in
            Grid(alignment: .topLeading, horizontalSpacing: 10, verticalSpacing: 4) {
                ForEach(Array(approval.parts[part].enumerated()), id: \.offset) { _, row in
                    GridRow {
                        if row.isWarning {
                            Label(row.name, systemImage: "exclamationmark.triangle.fill").fontWeight(.semibold).labelStyle(TightLabel())
                        } else {
                            VStack(alignment: .leading, spacing: 0) {
                                Text(row.name)
                                if row.isContinued { Text("continued").sized(10).italic() }
                            }
                            .foregroundStyle(Look.quiet)
                        }
                        Text(row.value).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            .sized(12)
        }
    }
}
