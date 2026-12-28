/// Plain numbers about the pictures, for the person to look at. Nothing of what a picture shows is in them.
public struct PictureNumbers: Sendable, Equatable {
    /// Whether pictures may leave now.
    public var sends = false
    /// The most pictures a second now: the lower one of what the person and the server chose.
    public var rate: Int?
    /// How many the server counted in the second before its last question to the model.
    public var arrived: Int?
    /// How old the newest picture was at that question.
    public var ageMs: Int?

    public init(sends: Bool = false, rate: Int? = nil, arrived: Int? = nil, ageMs: Int? = nil) {
        (self.sends, self.rate, self.arrived, self.ageMs) = (sends, rate, arrived, ageMs)
    }

    /// The largest numbers that are taken from a server.
    static let mostArrived = 1000
    static let mostAgeMs = 86_400_000

    /// What a `maximus.speed` message says, if it makes sense.
    func counted(_ message: JSONValue) -> PictureNumbers? {
        guard let arrived = message["pictures"]?.int, (0...Self.mostArrived).contains(arrived),
            let age = message["picture_age_ms"]?.int, (0...Self.mostAgeMs).contains(age)
        else { return nil }
        return PictureNumbers(sends: sends, rate: rate, arrived: arrived, ageMs: age)
    }

    public var rateText: String {
        guard sends else { return "None now" }
        let most = rate.map { "Up to \($0) a second" } ?? "As many as the connection takes"
        return arrived.map { "\(most), \($0) arrived in the last second" } ?? most
    }

    public var ageText: String {
        guard let ageMs else { return "Not known yet" }
        return ageMs < 1000 ? "\(ageMs) ms" : "\((Double(ageMs) / 100).rounded() / 10) s"
    }
}
