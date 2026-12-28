/// Words that may stop, limit or change the work. The same as in `server/src/maximus_server/rules.py`, which a test compares.
enum Limits {
    static func of(_ text: String) -> [String] {
        let plain = SameWords.plain(text)
        return expression.found(in: plain).map { String(plain[$0.whole]) }
    }

    /// Their steps cannot be undone.
    static let risky: Set<String> = [
        "close", "quit", "delete", "remove", "send", "share", "buy", "pay", "submit", "post", "publish", "install", "erase", "discard",
        "trash", "order", "purchase", "empty", "cancel", "unsubscribe",
    ]

    static let pattern =
        #"\b(?:\w+n't|dont|no|not|nope|nah|never|cannot|without|avoid|refrain|none|nothing|nobody|neither|nor|"#
        + #"stop\w*|wait|hold|hang|pause|cancel\w*|abort|halt|quit|enough|whoa|woah|freeze|undo|revert|"#
        + #"forget|nevermind|scratch|leave|skip|ignore|careful|slow|slowly|"#
        + #"only|just|except|unless|until|till|before|instead|rather|but|not yet|later|"#
        + #"actually|sorry|w?hoops|oops|wrong|mean|meant|mistake|hate|first|at most|no more than|up to|"#
        + #"(?:ask|tell|show|check with) me|let me (?:see|look|check|read)|"#
        + #"second thought|changed? my mind|drop (?:it|that)|hands off|cease|(?:kill|end) it|knock it off|"#
        + #"let (?:it be|me think)|nuh|negative|"#
        + #"(?:go|back|take it|take that) (?:back|off)|let go|"#
        + #"one (?:sec|second|moment|minute)|a (?:sec|second|moment|minute))\b"#

    private static let expression = Pattern(pattern)
}
