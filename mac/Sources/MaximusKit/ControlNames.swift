/// Gives each control a name that says nothing about it, so that the core notices when a yes would reach another control
/// with the same words. The same control keeps its name, and no name is ever used twice.
struct ControlNames {
    /// A control that was forgotten gets a new name, so at worst the core asks once more.
    static let most = 200
    private var known: [(control: ControlIdentity, name: String)] = []
    private var count = 0

    /// Empty when it is not known which control it was. The core then lets nobody say yes to it.
    mutating func name(for control: ControlIdentity?) -> String {
        guard let control else { return "" }
        if let old = known.first(where: { $0.control == control }) { return old.name }
        count += 1
        known = (known + [(control, "c\(count)")]).suffix(Self.most)
        return "c\(count)"
    }

    mutating func forget() { known = [] }
}
