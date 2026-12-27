import ApplicationServices
import Foundation

/// What an app has said during one look at its window, so that nothing is asked twice. Every question to another app takes
/// more than a millisecond, whether it is for one thing or for nine, and a large window has hundreds of parts.
///
/// Only for one look: the next one asks everything again, or the card would miss a change. What did not answer is not kept
/// either, so it can still be asked again.
final class Answers {
    /// As the app gave it. A control in it must not hold on to these answers, or they would never go away.
    private struct Answer { let value: Any? }
    private var known: [AnyHashable: [String: Answer]] = [:]
    private var owners: [pid_t: Owner] = [:]
    /// Those that did not answer many things at once. It is not tried again, because each try can take long.
    fileprivate var onlyOneByOne: Set<AnyHashable> = []
    /// Whose many answers were the last thing that any app was asked for. Nothing is newer than they are.
    fileprivate var newest: AnyHashable?

    /// The same control, and everything that is reached from it, with these answers.
    func keeping(_ element: Element) -> Element {
        element.node is KeptNode ? element : Element(KeptNode(node: element.node, asking: element.node, answers: self))
    }

    /// `ask` runs only if there is no answer yet.
    fileprivate func answer(_ id: AnyHashable, _ name: String, _ ask: () throws -> Any?) rethrows -> Any? {
        if let kept = known[id]?[name] { return keeping(kept.value) }
        newest = nil
        let value = try ask()
        keep(id, name, value)
        return keeping(value)
    }

    fileprivate func kept(_ id: AnyHashable, _ name: String) -> Any? { known[id]?[name]?.value }

    fileprivate func has(_ id: AnyHashable, _ names: [String]) -> Bool {
        guard let kept = known[id] else { return false }
        return names.allSatisfy { kept[$0] != nil }
    }

    fileprivate func keep(_ id: AnyHashable, _ name: String, _ value: Any?) {
        known[id, default: [:]][name] = Answer(value: value)
    }

    fileprivate func forget(_ id: AnyHashable, _ name: String) { known[id]?[name] = nil }

    private func keeping(_ value: Any?) -> Any? {
        if let one = value as? Element { return keeping(one) }
        if let many = value as? [Element] { return many.map { keeping($0) as Element } }
        return value
    }

    /// Nearly every part of a window belongs to the same process.
    func owner(of process: pid_t, find: (pid_t) -> Owner) -> Owner {
        if let kept = owners[process] { return kept }
        let owner = find(process)
        owners[process] = owner
        return owner
    }
}

/// A control during one look.
private struct KeptNode: AskableNode {
    let node: any AccessibleNode
    /// Whom to ask what is not known yet. It can already know which of many answers were errors.
    let asking: any AccessibleNode
    let answers: Answers

    func read(_ name: String) throws -> Any? {
        if name == kAXValueAttribute { try checkThatItIsShown() }
        return try answers.answer(id, name) { try asking.read(name) }
    }

    /// Whether a field hides what it holds has to be the last answer before that, because it can change while the window is
    /// read. No answer is not a no.
    private func checkThatItIsShown() throws {
        guard let role = answers.kept(id, kAXRoleAttribute) as? String, ItemWords.fields.contains(role), answers.newest != id
        else { return }
        guard try node.read(kAXSubroleAttribute) as? String != "AXSecureTextField" else {
            throw NoAnswer(why: "a field that hides its text now")
        }
    }

    func asked(_ names: [String]) -> any AccessibleNode { many(names) }

    private func many(_ names: [String]) -> KeptNode {
        guard !answers.has(id, names), !answers.onlyOneByOne.contains(id), let askable = node as? any AskableNode else { return self }
        answers.newest = nil
        guard let many = askable.asked(names) as? KnownNode else {
            answers.onlyOneByOne.insert(id)
            return self
        }
        var errors: [String: Result<Any?, NoAnswer>] = [:]
        for (name, answer) in many.known {
            switch answer {
            case .success(let value): answers.keep(id, name, value)
            case .failure:
                errors[name] = answer
                answers.forget(id, name)
            }
        }
        if errors[kAXSubroleAttribute] == nil, names.contains(kAXSubroleAttribute) { answers.newest = id }
        return KeptNode(node: node, asking: KnownNode(node: node, known: errors), answers: answers)
    }

    var owner: Owner? {
        guard let real = node as? RealNode else { return node.owner }
        return real.process.map { answers.owner(of: $0, find: RealNode.owner(of:)) }
    }
    /// Never kept: a password can be asked for at any moment.
    var isSecureInputOn: Bool { node.isSecureInputOn }
    var id: AnyHashable { node.id }
    func actions() throws -> [String] { try node.actions() }
    func frame(of range: NSRange) throws -> CGRect? { try node.frame(of: range) }
    func characters(in range: NSRange) throws -> String? { try node.characters(in: range) }
    func shownCharacters() throws -> NSRange? { try node.shownCharacters() }
}

extension Element {
    /// For a control that is read as a whole soon after: during a look, all that is needed of it comes with the first question.
    var early: Element { node is KeptNode ? asked : self }
}
