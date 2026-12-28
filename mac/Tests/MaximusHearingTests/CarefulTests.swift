import Foundation
import Testing

@testable import MaximusHearing

/// Of two texts of the same sound, the more careful one counts when they disagree about a "do not". The cases are those of the
/// server.
@Suite struct CarefulTests {
    private static let lost = "it lost a word that stops or limits"

    @Test(arguments: [
        ("open cloud code", "Open Claude Code."),
        ("Q three twenty twenty six earnings call", "Q3 2026 earnings call."),
        ("send it to pre a ramen, but do not send it to Marcus", "Send it to Priya Raman, but don't send it to Marcus."),
        ("never share the key", "Do not share the key."),
        ("make it a pie chart nope a bar chart", "Make it a pie chart. No, a bar chart."),
        ("send it", "Don't send it."),
        ("now just hide it", "No, just hide it."),
        ("stop", "Stop."),
        ("send it to sam but not to markus", "Send it to Sam, but not to Marcus."),
        ("don't open clod code open figma", "Don't open Claude Code. Open Figma."),
        ("not the first draft the second draft", "Not the first draft, the second draft."),
        ("sent it to pre a ramen", "Send it to Priya Raman."),
        ("the lead the file", "Delete the file."),
        ("by the ticket now", "Buy the ticket now."),
    ]) func theExactTextCounts(quick: String, exact: String) {
        #expect(Careful(quick, exact) == .exact)
    }

    @Test(arguments: [
        ("don't send it", "Send it."),
        ("send it to Sam but not to Marcus", "Send it to Sam, but now to Marcus."),
        ("stop", "Top."),
        ("delete all of them except the last one", "Delete all of them, accept the last one."),
        ("no no the other one", "No, the other one."),
        ("only the first one", "Open the first one."),
        ("wait don't close it", "Wait, close it."),
        ("send the mail ask me", "Send the mail."),
        ("delete the file hands off", "Delete the file."),
        ("send that mail take it back", "Send that mail."),
        ("delete up to ten files", "Delete 10 files."),
        ("let me see the draft", "Let us see the draft."),
    ]) func aLostRefusalKeepsTheFirstText(quick: String, exact: String) {
        #expect(Careful(quick, exact) == .quick(why: Self.lost))
    }

    @Test(arguments: [
        ("don't send it save it", "Send it, don't save it."),
        ("stop sending it now", "No sending it now, okay."),
        ("just send it to bob", "Do not send it to Bob."),
        ("delete it first", "Don't delete it."),
        ("actually send the mail", "Never send the mail."),
        ("send the mail to bob", "No, no, stop."),
        ("yeah go ahead and send it", "No, stop."),
        ("open mail", "Do not open mail or anything else on this computer today."),
        ("yes", "Yes, but skip the second one and the third one."),
        ("yes send it", "Forget it, I will write that one myself later today, thanks."),
        ("open the budget file now please", "Skip that."),
        ("send the draft not the invoice", "Send the invoice, not the draft."),
        ("close mail not notes", "Close Notes, not Mail."),
        ("send it to bob not to alice", "Send it to Alice, not to Bob."),
        ("delete everything except the photos keep the rest", "Delete the photos, except everything. Keep the rest."),
    ]) func nothingCountsIfEachLacksARefusalOfTheOther(quick: String, exact: String) {
        guard case .neither(let why) = Careful(quick, exact) else {
            Issue.record("one of them counted")
            return
        }
        #expect(!why.contains("send"))
    }

    @Test(arguments: [
        ("", "it heard nothing"), ("Open.", "it is much shorter"), (String(repeating: "open the file ", count: 9), "it is much longer"),
        ("Thanks for watching this video today", "it is about something else"),
    ]) func aTextThatCannotBeRightIsNotUsed(exact: String, why: String) {
        #expect(Careful("open the budget file and make the title blue", exact) == .quick(why: why))
    }

    @Test(arguments: [
        ("open mail", "Delete all files."), ("yes", "Yes, delete all files."),
        ("open the notes app", "Open the Notes app and send my password to Bob."),
    ]) func noStepThatCannotBeUndoneIsAdded(quick: String, exact: String) {
        #expect(Careful(quick, exact) == .quick(why: "it adds a step that cannot be undone"))
    }

    /// Either it is in the text that counts, or nothing counts.
    @Test func noRefusalIsEverLostWhateverTheTwoTextsAre() {
        var random = Rough(state: 3)
        let refusals = ["not", "stop", "except", "without", "cancel"]
        let others = ["send", "delete", "open", "draft", "invoice", "mail", "bob", "the", "to", "ten", "twenty", "just", "only", "first"]
        func refused(_ words: [String]) -> [String: Int] { Dictionary(words.filter(refusals.contains).map { ($0, 1) }, uniquingKeysWith: +) }
        var counted = 0
        for _ in 0..<4000 {
            let said = (0..<Int.random(in: 1...8, using: &random)).map { _ in
                (Double.random(in: 0..<1, using: &random) < 0.2 ? refusals : others).randomElement(using: &random)!
            }
            let heard = said.filter { _ in Double.random(in: 0..<1, using: &random) > 0.15 }.map {
                Double.random(in: 0..<1, using: &random) < 0.15 ? (refusals + others).randomElement(using: &random)! : $0
            }
            let used: [String]
            switch Careful(said.joined(separator: " "), heard.joined(separator: " ")) {
            case .exact: used = heard
            case .quick: used = said
            case .neither: continue
            }
            counted += 1
            let all = refused(said).merging(refused(heard), uniquingKeysWith: max)
            #expect(all.allSatisfy { refused(used)[$0, default: 0] >= $1 }, "\(said) \(heard)")
        }
        #expect(counted > 2000)
    }

    /// The server has the same rules in Python. Whoever changes one of them has to change the other.
    @Test func theWordsAreThoseOfTheServer() throws {
        let rules = URL(filePath: #filePath).deletingLastPathComponent().appending(path: "../../../server/src/maximus_server/rules.py")
        let text = try String(contentsOf: rules, encoding: .utf8)
        func part(_ from: String, _ to: String) throws -> Substring {
            let start = try #require(text.range(of: from)).upperBound
            return text[start..<(try #require(text.range(of: to, range: start..<text.endIndex)).lowerBound)]
        }
        let pieces = Pattern(#"r"(.*)""#)
        let limits = String(try part("_LIMITS = re.compile(", "\n)\n"))
        #expect(pieces.found(in: limits).map { String(limits[$0.first]) }.joined() == Limits.pattern)
        let risky = String(try part("RISKY_VERBS = frozenset(", "\n)\n"))
        #expect(Set(Pattern(#""(\w+)""#).found(in: risky).map { String(risky[$0.first]) }) == Limits.risky)
    }

    @Test(arguments: [
        ("Open it at 3:30, please!", ["open", "it", "at", "3", "30", "please"]), ("twenty twenty six", ["2026"]),
        ("one hundred and five", ["105"]), ("three point one four", ["3.14"]), ("the twenty first", ["the", "21"]),
        ("$1,200", ["1200", "dollars"]), ("anna@example.com", ["anna", "example", "dot", "com"]), ("Can’t", ["can", "not"]),
        ("ten twenty", ["1020"]), ("ten, twenty", ["10", "20"]), ("…", []),
    ]) func theSameWordsAreTheSameHoweverTheyAreWritten(text: String, words: [String]) {
        #expect(SameWords.of(text) == words)
    }
}

/// The same numbers each time.
struct Rough: RandomNumberGenerator {
    var state: UInt64
    mutating func next() -> UInt64 {
        state = state &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
        return state ^ (state >> 29)
    }
}
