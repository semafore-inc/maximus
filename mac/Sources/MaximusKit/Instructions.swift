/// The person's lasting wishes, as they wrote them in Settings. Nothing on the screen can change them.
public enum Instructions {
    /// As in the contract.
    public static let most = 2000

    /// How many characters it is too long. 0 if it fits.
    public static func excess(_ text: String) -> Int { max(0, trimmed(text).count - most) }

    /// Never a part of them, because half of a text can say the opposite of the whole.
    public static func usable(_ text: String) -> String {
        excess(text) == 0 ? String(String.UnicodeScalarView(trimmed(text))) : ""
    }

    /// What stands below the field.
    public static func note(_ text: String) -> String {
        let excess = excess(text)
        guard excess == 0 else {
            return "This is \(excess) \(excess == 1 ? "character" : "characters") too long. Until it is shorter, Maximus uses none of it."
        }
        return "Maximus follows them in every request, also after “Forget this conversation”. An older server ignores them. They are sent to "
            + "your server, and it passes them on to the model that it uses, so write no passwords here. Maximus still asks you before "
            + "it does something serious."
    }

    /// Without the blanks at either end, by the core's own rule. Foundation also takes away invisible characters that the core counts.
    private static func trimmed(_ text: String) -> Substring.UnicodeScalarView {
        var rest = Substring(text).unicodeScalars
        while rest.first?.properties.isWhitespace == true { rest.removeFirst() }
        while rest.last?.properties.isWhitespace == true { rest.removeLast() }
        return rest
    }
}
