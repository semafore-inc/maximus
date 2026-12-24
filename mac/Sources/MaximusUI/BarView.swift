import MaximusKit
import SwiftUI

/// The bar: one field for typing and voice, the buttons for the state it is in, and a line that always says whether
/// the microphone is on and where the screen goes.
public struct BarView: View {
    @Bindable var model: AppModel
    @FocusState private var isTyping: Bool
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
                if let approval = session.approval {
                    Divider()
                    ApprovalCard(
                        approval: approval, changed: session.approvalChanged, canSayYes: session.canSayYes,
                        // Someone writing to Maximus may press Command and Return to send it. That is not a yes.
                        keysAnswer: model.fieldText.isEmpty, focusRequests: model.reviewRequests
                    ) { session.answer(approval, yes: $0) }
                        .id(approval.digest)
                }
            }
            .panelShape()
            .compositingGroup()
            .shadow(color: .black.opacity(0.22), radius: 7, y: 3)
            if let problem = session.problem { noteRow(problem, icon: "exclamationmark.triangle", remove: session.clearProblem) }
            if !session.reply.isEmpty, session.approval == nil { noteRow(session.reply, icon: nil, remove: session.clearReply) }
            if !session.drawings.isEmpty { drawingsRow }
        }
        .frame(width: 400 * scale)
        .padding(10)
        .onChange(of: model.fieldRequests) { isTyping = true }
        .onChange(of: words.state) { _, state in announce(state == "Working" ? state : "\(state). \(words.headline)") }
        .onChange(of: session.approval) { old, new in
            if let new, old != nil || session.approvalChanged { announce("This changed. \(new.summary)") }
        }
        .onChange(of: session.problem) { _, problem in announce(problem ?? "") }
        .onChange(of: session.reply) { _, reply in announce(reply) }
        .onChange(of: session.notice) { _, notice in announce(notice) }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Maximus")
    }

    private func announce(_ text: String) {
        if !text.isEmpty { AccessibilityNotification.Announcement(text).post() }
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
    private var isInvitation: Bool { session.bar == .idle && session.notice.isEmpty }
    private var showsHeadline: Bool { !isTyping || words.state != "Ready" }

    private var field: some View {
        ZStack(alignment: .leading) {
            TextField("Ask Maximus", text: $model.fieldText, prompt: Text(showsHeadline ? "" : "Type to Maximus"))
                .textFieldStyle(.plain)
                .focused($isTyping)
                .onSubmit { model.submitField() }
                .accessibilityLabel("Ask Maximus")
                .accessibilityHint(words.headline)
            if showsHeadline, model.fieldText.isEmpty {
                // The end of a long sentence matters most, so the start is what gets cut.
                Text(words.headline).lineLimit(1).truncationMode(session.transcript.isEmpty ? .tail : .head)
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

    private func help(_ button: BarButton) -> String {
        switch button {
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
            if let badge = session.linkState.badge(isPractice: model.demo != nil, bar: session.bar) {
                Label(badge.words, systemImage: badge.icon).foregroundStyle(Look.quiet).fixedSize()
                    .help(model.demo != nil ? "This is the practice window. Nothing is sent" : session.linkState.words)
            }
            Spacer(minLength: 0)
            Label(session.looking.words, systemImage: session.looking.icon)
                .foregroundStyle(isLooking ? Look.hotText : Look.quiet).truncationMode(.middle)
            // In every state, also the ones whose buttons leave no room for a mute button above.
            Button { session.toggleMicrophone() } label: {
                Label(session.microphone.words, systemImage: session.microphone.icon)
                    .foregroundStyle(session.microphone == .on ? Look.hotText : Look.quiet).fixedSize()
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .help(session.microphone == .on ? help(.mute) : help(.talk))
            .accessibilityHint(session.microphone == .on ? help(.mute) : help(.talk))
        }
        .sized(11).lineLimit(1).labelStyle(TightLabel())
        .padding(.horizontal, 9).padding(.vertical, 4)
        .accessibilityElement(children: .contain)
    }

    private var isLooking: Bool { if case .yes = session.looking { true } else { false } }

    private func noteRow(_ text: String, icon: String?, remove: @escaping () -> Void) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            if let icon { Image(systemName: icon).sized(12).foregroundStyle(.white).accessibilityLabel("Problem") }
            Text(text).sized(13).foregroundStyle(.white).fixedSize(horizontal: false, vertical: true)
            Button { remove() } label: { Image(systemName: "xmark").sized(9, .bold).foregroundStyle(.white) }
                .buttonStyle(.plain).accessibilityLabel("Remove this message")
        }
        .padding(.horizontal, 11).padding(.vertical, 6)
        .background(Look.ink, in: .rect(cornerRadius: 9))
        .overlay(RoundedRectangle(cornerRadius: 9).strokeBorder(.white.opacity(0.35)))
        .frame(maxWidth: .infinity)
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

struct TightLabel: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 4) {
            configuration.icon
            configuration.title
        }
    }
}

/// What will happen, in full, and two ordinary buttons. There is no countdown. Maximus cannot press either one: the
/// core refuses its own windows, the input layer checks again, and the window drops events with Maximus's mark.
public struct ApprovalCard: View {
    let approval: Approval
    let changed: Bool
    let canSayYes: Bool
    let keysAnswer: Bool
    let focusRequests: Int
    let answer: (Bool) -> Void
    /// A long message has to be seen to its end before a yes counts.
    @State private var sawEnd = false
    /// For tests.
    var onEnd: () -> Void = {}
    @FocusState private var onNo: Bool
    @Environment(\.textScale) private var scale

    public init(
        approval: Approval, changed: Bool = false, canSayYes: Bool = true, keysAnswer: Bool = true, focusRequests: Int = 0,
        answer: @escaping (Bool) -> Void
    ) {
        self.approval = approval
        self.changed = changed
        self.canSayYes = canSayYes
        self.keysAnswer = keysAnswer
        self.focusRequests = focusRequests
        self.answer = answer
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text(approval.summary).sized(14, .semibold).fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if changed {
                Label("This changed. Please read it again.", systemImage: "exclamationmark.arrow.circlepath")
                    .sized(12, .semibold).labelStyle(TightLabel())
            }
            details
            HStack(spacing: 8) {
                Button("No, don't") { answer(false) }
                    .buttonStyle(PillButton(kind: .dark)).focused($onNo)
                    .keyboardShortcut(keysAnswer ? KeyboardShortcut(.delete, modifiers: .command) : nil)
                    .help("Command and Delete")
                Button("Yes, go ahead") { answer(true) }.buttonStyle(PillButton())
                    .keyboardShortcut(keysAnswer ? KeyboardShortcut(.return, modifiers: .command) : nil)
                    .help("Command and Return")
                    .disabled(!canSayYes || !sawEnd).opacity(canSayYes && sawEnd ? 1 : 0.5)
                Spacer(minLength: 0)
            }
            Label(
                keysAnswer ? "No time limit. Yes is ⌘ Return, no is ⌘ Delete." : "No time limit. The keys work once the field above is empty.",
                systemImage: "clock"
            )
            .sized(11).foregroundStyle(Look.quiet).labelStyle(TightLabel())
        }
        .padding(11)
        .onChange(of: focusRequests) { onNo = true }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Maximus asks: \(approval.summary)")
    }

    private var details: some View {
        let height = 220 * scale
        return ScrollViewReader { scroller in
            ScrollView {
                Grid(alignment: .topLeading, horizontalSpacing: 10, verticalSpacing: 4) {
                    ForEach(Array(approval.rows.enumerated()), id: \.offset) { _, detail in
                        GridRow {
                            if detail.isWarning {
                                Label(detail.name, systemImage: "exclamationmark.triangle.fill").fontWeight(.semibold).labelStyle(TightLabel())
                            } else {
                                Text(detail.name).foregroundStyle(Look.quiet)
                            }
                            Text(detail.value).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .sized(12)
                Color.clear.frame(height: 1).id("end")
                    .background(GeometryReader { Color.clear.preference(key: EndKey.self, value: $0.frame(in: .named("details")).maxY) })
            }
            .coordinateSpace(name: "details")
            .frame(maxHeight: height).fixedSize(horizontal: false, vertical: true)
            .onPreferenceChange(EndKey.self) { end in
                MainActor.assumeIsolated { 
                    guard !sawEnd, end > 0, end <= height + 4 else { return }
                    sawEnd = true
                    onEnd()
                }
            }
            if !sawEnd {
                Button { scroller.scrollTo("end", anchor: .bottom) } label: { Label("There is more. Go to the end", systemImage: "arrow.down") }
                    .buttonStyle(PillButton()).keyboardShortcut(.downArrow, modifiers: .command).help("Command and Down")
            }
        }
    }
}

private struct EndKey: PreferenceKey {
    static let defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}
