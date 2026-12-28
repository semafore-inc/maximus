/// Another model that hears whole sentences, in a program of its own. To use a new one, describe it here: see `NanoFiles.model`.
struct SecondModel: Sendable {
    /// How many sentences in a row may come too late before its program is started anew. It may just be slow.
    static let mostLate = 5

    /// For the log.
    let name: String
    let kind: Again.Kind
    /// The name under which its program looks for its key.
    let keyName: String
    let command: @Sendable (UInt16) -> [String]
    let compare: @Sendable () throws -> Helper.Look?
}
