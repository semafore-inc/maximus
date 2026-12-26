import AppKit
import MaximusKit
import SwiftUI

/// Maximus's colours. Each one is readable on its background in light and dark.
enum Look {
    static let hot = Color(red: 0.76, green: 0.094, blue: 0.357)
    static let hotText = dynamic(light: NSColor(srgbRed: 0.69, green: 0.08, blue: 0.32, alpha: 1), dark: NSColor(srgbRed: 1, green: 0.55, blue: 0.71, alpha: 1))
    static let ink = Color(red: 0.114, green: 0.122, blue: 0.137)
    /// The strongest neutral button: dark on light, light on dark.
    static let strong = dynamic(light: NSColor(srgbRed: 0.114, green: 0.122, blue: 0.137, alpha: 1), dark: NSColor(white: 0.93, alpha: 1))
    static let onStrong = dynamic(light: .white, dark: NSColor(white: 0.1, alpha: 1))
    static let card = dynamic(light: .white, dark: NSColor(srgbRed: 0.15, green: 0.157, blue: 0.17, alpha: 1))
    static let quiet = dynamic(light: NSColor(white: 0.27, alpha: 1), dark: NSColor(white: 0.78, alpha: 1))
    static let line = dynamic(light: NSColor(white: 0, alpha: 0.14), dark: NSColor(white: 1, alpha: 0.2))
    static let strongLine = dynamic(light: NSColor(white: 0, alpha: 0.7), dark: NSColor(white: 1, alpha: 0.8))

    private static func dynamic(light: NSColor, dark: NSColor) -> Color {
        Color(nsColor: NSColor(name: nil) { $0.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light })
    }
}

private struct TextScaleKey: EnvironmentKey { static let defaultValue: CGFloat = 1 }
extension EnvironmentValues {
    var textScale: CGFloat {
        get { self[TextScaleKey.self] }
        set { self[TextScaleKey.self] = newValue }
    }
}

/// Text in the size chosen in Maximus's settings.
private struct Sized: ViewModifier {
    @Environment(\.textScale) private var scale
    let size: CGFloat
    let weight: Font.Weight
    func body(content: Content) -> some View { content.font(.system(size: size * scale, weight: weight)) }
}

extension View {
    func sized(_ size: CGFloat, _ weight: Font.Weight = .regular) -> some View { modifier(Sized(size: size, weight: weight)) }

    func textSize(_ size: TextSize) -> some View {
        environment(\.textScale, NSFont.preferredFont(forTextStyle: .body).pointSize / 13 * size.scale)
    }

    func panelShape(radius: CGFloat = 12) -> some View { modifier(PanelShape(radius: radius)) }
}

/// Follows the text size in Settings while the window is open.
public struct FollowingTextSize<Content: View>: View {
    let model: AppModel
    let content: Content
    public init(_ model: AppModel, @ViewBuilder content: () -> Content) {
        self.model = model
        self.content = content()
    }
    public var body: some View { content.textSize(model.settings.textSize) }
}

private struct PanelShape: ViewModifier {
    @Environment(\.colorSchemeContrast) private var contrast
    let radius: CGFloat
    func body(content: Content) -> some View {
        content.background(Look.card, in: .rect(cornerRadius: radius))
            .overlay {
                RoundedRectangle(cornerRadius: radius)
                    .strokeBorder(contrast == .increased ? Look.strongLine : Look.line, lineWidth: contrast == .increased ? 2 : 1)
            }
    }
}

/// Maximus's mark: an M made of two strokes.
struct Logo: View {
    var size: CGFloat = 20
    var body: some View {
        Canvas { context, area in
            let unit = area.width / 26
            context.fill(Path(roundedRect: CGRect(origin: .zero, size: area), cornerRadius: 8 * unit), with: .color(Look.ink))
            func stroke(_ points: [(CGFloat, CGFloat)], _ color: Color) {
                var path = Path()
                path.addLines(points.map { CGPoint(x: $0.0 * unit, y: $0.1 * unit) })
                context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: 3.2 * unit, lineCap: .round, lineJoin: .round))
            }
            stroke([(6.5, 19), (6.5, 8.5), (13, 15)], .white)
            stroke([(13, 15), (19.5, 8.5), (19.5, 19)], Color(red: 1, green: 0.49, blue: 0.67))
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

struct PillButton: ButtonStyle {
    enum Kind { case plain, dark, hot }
    var kind = Kind.plain
    var iconOnly = false
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.textScale) private var scale
    @Environment(\.colorSchemeContrast) private var contrast

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .sized(12, .semibold).lineLimit(1).fixedSize()
            .padding(.horizontal, iconOnly ? 0 : 9)
            .frame(minWidth: 26 * scale, minHeight: 26 * scale)
            .foregroundStyle(kind == .plain ? Color.primary : kind == .dark ? Look.onStrong : .white)
            .background(background.opacity(configuration.isPressed ? 0.7 : 1), in: .rect(cornerRadius: 7))
            .overlay {
                if kind == .plain && !iconOnly || contrast == .increased {
                    RoundedRectangle(cornerRadius: 7).strokeBorder(contrast == .increased ? Look.strongLine : Look.line)
                }
            }
            .contentShape(.rect(cornerRadius: 7))
            .opacity(isEnabled ? 1 : 0.35)
    }

    private var background: Color {
        switch kind {
        case .plain: iconOnly ? .clear : Look.card
        case .dark: Look.strong
        case .hot: Look.hot
        }
    }
}
