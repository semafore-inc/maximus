import AppKit
import SwiftUI

/// The same colours as the bar. Each one is readable on its background in light and dark.
enum Tone {
    static let page = dynamic(.white, NSColor(srgbRed: 0.15, green: 0.157, blue: 0.17, alpha: 1))
    static let box = dynamic(NSColor(white: 0.955, alpha: 1), NSColor(srgbRed: 0.2, green: 0.21, blue: 0.225, alpha: 1))
    static let quiet = dynamic(NSColor(white: 0.27, alpha: 1), NSColor(white: 0.78, alpha: 1))
    static let line = dynamic(NSColor(white: 0, alpha: 0.18), NSColor(white: 1, alpha: 0.24))
    static let strongLine = dynamic(NSColor(white: 0, alpha: 0.7), NSColor(white: 1, alpha: 0.8))
    static let good = dynamic(NSColor(srgbRed: 0.05, green: 0.42, blue: 0.2, alpha: 1), NSColor(srgbRed: 0.5, green: 0.87, blue: 0.6, alpha: 1))
    static let care = dynamic(NSColor(srgbRed: 0.6, green: 0.27, blue: 0, alpha: 1), NSColor(srgbRed: 1, green: 0.75, blue: 0.4, alpha: 1))
    static let hot = Color(red: 0.76, green: 0.094, blue: 0.357)
    static let side = Color(red: 0.12, green: 0.227, blue: 0.29)

    private static func dynamic(_ light: NSColor, _ dark: NSColor) -> Color {
        Color(nsColor: NSColor(name: nil) { $0.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light })
    }
}

private struct ScaleKey: EnvironmentKey { static let defaultValue: CGFloat = 1 }
extension EnvironmentValues {
    var setupScale: CGFloat {
        get { self[ScaleKey.self] }
        set { self[ScaleKey.self] = newValue }
    }
}

private struct Scaled: ViewModifier {
    @Environment(\.setupScale) private var scale
    let size: CGFloat, weight: Font.Weight
    func body(content: Content) -> some View {
        content.font(.system(size: size * scale, weight: weight)).fixedSize(horizontal: false, vertical: true)
    }
}

extension View {
    func words(_ size: CGFloat = 14, _ weight: Font.Weight = .regular) -> some View { modifier(Scaled(size: size, weight: weight)) }
    /// Tab reaches it and the space bar presses it, whatever is set for keyboard navigation in System Settings.
    func reachable(_ press: @escaping () -> Void) -> some View { modifier(Reachable(press: press)) }
}

private struct Reachable: ViewModifier {
    let press: () -> Void
    @FocusState private var isHere: Bool
    func body(content: Content) -> some View {
        content.focusable(interactions: .edit).focused($isHere).focusEffectDisabled()
            .onKeyPress(.space) {
                press()
                return .handled
            }
            .overlay { if isHere { RoundedRectangle(cornerRadius: 9).stroke(Color.accentColor, lineWidth: 3).padding(-3) } }
    }
}

/// A button that Tab reaches.
struct SetupButton: View {
    enum Kind { case plain, main, hot }
    let title: String
    var icon: String?
    var kind = Kind.plain
    let action: () -> Void
    @Environment(\.isEnabled) private var isEnabled

    init(_ title: String, icon: String? = nil, kind: Kind = .plain, action: @escaping () -> Void) {
        (self.title, self.icon, self.kind, self.action) = (title, icon, kind, action)
    }

    var body: some View {
        Button(action: action) {
            if let icon { Label(title, systemImage: icon) } else { Text(title) }
        }
        .buttonStyle(SetupButtonStyle(kind: kind))
        .reachable { if isEnabled { action() } }
    }
}

private struct SetupButtonStyle: ButtonStyle {
    let kind: SetupButton.Kind
    @Environment(\.setupScale) private var scale
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.colorScheme) private var scheme
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size: 13 * scale, weight: .semibold))
            .padding(.horizontal, 14).padding(.vertical, 7)
            .foregroundStyle(kind == .hot ? .white : kind == .main ? (scheme == .dark ? .black : .white) : Color.primary)
            .background(background.opacity(configuration.isPressed ? 0.7 : 1), in: .rect(cornerRadius: 8))
            .overlay {
                if kind == .plain || contrast == .increased {
                    RoundedRectangle(cornerRadius: 8).strokeBorder(contrast == .increased ? Tone.strongLine : Tone.line)
                }
            }
            .opacity(isEnabled ? 1 : 0.5)
            .contentShape(.rect(cornerRadius: 8))
    }

    private var background: Color {
        switch kind {
        case .plain: Tone.page
        case .main: scheme == .dark ? Color(white: 0.93) : Color(white: 0.12)
        case .hot: Tone.hot
        }
    }
}

/// An icon, a few bold words and an explanation.
struct Point: View {
    let icon: String
    let title: String
    let text: String
    @Environment(\.setupScale) private var scale

    init(_ icon: String, _ title: String, _ text: String) { (self.icon, self.title, self.text) = (icon, title, text) }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Image(systemName: icon).font(.system(size: 15 * scale)).foregroundStyle(Tone.hotText).frame(width: 24 * scale).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).words(14, .semibold)
                Text(text).words(13).foregroundStyle(Tone.quiet)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

extension Tone {
    static let hotText = dynamicHot
    private static let dynamicHot = Color(nsColor: NSColor(name: nil) {
        $0.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            ? NSColor(srgbRed: 1, green: 0.55, blue: 0.71, alpha: 1) : NSColor(srgbRed: 0.69, green: 0.08, blue: 0.32, alpha: 1)
    })
}

enum NoticeKind { case good, care, plain }

/// A box with an icon and words, so that no meaning hangs on the colour alone.
struct Notice<Extra: View>: View {
    typealias Kind = NoticeKind
    let kind: Kind
    let text: String
    let extra: Extra
    @Environment(\.setupScale) private var scale

    init(_ kind: Kind, _ text: String, @ViewBuilder extra: () -> Extra) {
        (self.kind, self.text) = (kind, text)
        self.extra = extra()
    }
    init(_ kind: Kind, _ text: String) where Extra == EmptyView { self.init(kind, text) { EmptyView() } }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: kind == .good ? "checkmark.circle.fill" : kind == .care ? "exclamationmark.triangle.fill" : "info.circle")
                    .font(.system(size: 14 * scale)).foregroundStyle(kind == .good ? Tone.good : kind == .care ? Tone.care : Tone.quiet)
                    .accessibilityHidden(true)
                Text(text).words(13.5, kind == .plain ? .regular : .medium)
            }
            extra
        }
        .padding(12).frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.box, in: .rect(cornerRadius: 10))
    }
}

/// A line with a tick box or a radio button, all of which can be pressed.
struct ChoiceRow: View {
    enum Kind { case tick, one }
    let kind: Kind
    let title: String
    var text: String?
    let isOn: Bool
    var isAvailable = true
    let press: () -> Void
    @Environment(\.setupScale) private var scale

    private var icon: String {
        switch kind {
        case .tick: isOn ? "checkmark.square.fill" : "square"
        case .one: isOn ? "largecircle.fill.circle" : "circle"
        }
    }

    var body: some View {
        Button(action: press) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Image(systemName: icon).font(.system(size: 15 * scale)).foregroundStyle(isOn ? Tone.hotText : Tone.quiet)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).words(14, .medium)
                    if let text { Text(text).words(12.5).foregroundStyle(Tone.quiet) }
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, 6).padding(.horizontal, 10).contentShape(.rect)
        }
        .buttonStyle(.plain).disabled(!isAvailable)
        .modifier(ReachableIf(isAvailable, press))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel([title, text].compactMap(\.self).joined(separator: ". "))
        .accessibilityValue(kind == .tick ? (isOn ? "ticked" : "not ticked") : "")
        .accessibilityAddTraits(isOn && kind == .one ? [.isButton, .isSelected] : .isButton)
        .accessibilityAction(.default) { if isAvailable { press() } }
    }
}

private struct ReachableIf: ViewModifier {
    let isOn: Bool, press: () -> Void
    init(_ isOn: Bool, _ press: @escaping () -> Void) { (self.isOn, self.press) = (isOn, press) }
    @ViewBuilder func body(content: Content) -> some View { if isOn { content.reachable(press) } else { content } }
}
