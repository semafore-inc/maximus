import Foundation
import Testing

@testable import MaximusKit

/// Long texts are shown in parts, because laying out all of one at once would hold up Stop.
struct TextPartsTests {
    static let worst = [
        "All of this is one text. ", "\n", "a\n", "aב", "مرحبا ", "नमस्ते ", "\u{FDFD}", "e\u{301}\u{302}", "\u{301}", "👨‍👩‍👧‍👦", "漢字", "\u{600}",
    ]

    @Test(arguments: worst) func noLetterIsLostAndNoPartIsTooLong(_ piece: String) {
        let text = String(repeating: piece, count: 20_000 / piece.unicodeScalars.count)
        let parts = TextParts.cut(text)
        #expect(parts.joined() == text && parts.count > 1)
        // As scalars, too: a comparison of strings takes different spellings of a letter as equal.
        #expect(parts.flatMap { Array($0.unicodeScalars) } == Array(text.unicodeScalars))
        #expect(parts.allSatisfy { !$0.isEmpty && TextParts.cost(of: $0) <= TextParts.mostCost })
    }

    @Test func aShortTextStaysInOnePart() {
        #expect(TextParts.cut("Done.\nAll of it.") == ["Done.\nAll of it."])
        #expect(TextParts.cut("") == [""])
    }

    @Test func aTextIsCutBetweenLinesOrElseBetweenWords() {
        let line = String(repeating: "word ", count: 30) + "end\n"
        #expect(TextParts.cut(String(repeating: line, count: 40)).allSatisfy { $0.hasSuffix("end\n") })
        #expect(TextParts.cut(String(repeating: "word ", count: 1000)).allSatisfy { $0.hasSuffix("word ") })
    }

    @Test func aLetterOfManySignsStaysWhole() {
        let family = "👨‍👩‍👧‍👦"
        #expect(TextParts.cut(String(repeating: family, count: 1000)).allSatisfy { $0.allSatisfy { String($0) == family } })
    }

    // MARK: Approvals

    private func approval(_ details: [Detail]) -> Approval { Approval(id: "a", digest: "d", summary: "Send?", details: details) }

    /// Puts the rows together again.
    private func whole(_ parts: [[PartRow]]) -> [Detail] {
        parts.joined().reduce(into: []) { rows, row in
            if row.isContinued, let last = rows.popLast() {
                rows.append(Detail(last.name + (row.isNameContinued ? row.name : ""), last.value + row.value))
            } else {
                rows.append(Detail(row.name, row.value))
            }
        }
    }

    @Test func anApprovalKeepsEveryRowInFull() {
        let long = String(repeating: "All of this is one text.\n", count: 800)
        let rows = [Detail("App", "Mail"), Detail("Text", long), Detail("", ""), Detail(long, "short"), Detail(long, long), Detail("To", "x@example.com")]
        let parts = approval(rows).parts
        #expect(whole(parts) == rows && parts.count > 10)
        #expect(parts.allSatisfy { part in part.reduce(0) { $0 + $1.cost } <= TextParts.mostCost })
        #expect(parts[0].map(\.name) == ["App", "Text"], "the first part is not left half empty")
        #expect(parts[1].first?.isContinued == true && parts[1].first?.name == "Text", "each part says what it belongs to")
    }

    @Test func manySmallRowsAreCutToo() {
        let rows = (0..<200).map { Detail("Field \($0)", "\($0)") }
        let parts = approval(rows).parts
        #expect(whole(parts) == rows && parts.allSatisfy { $0.count <= 15 })
    }

    @Test func warningsComeFirstAndStayWarnings() throws {
        let careful = Detail("Careful", "This may already have happened. Look before you say yes.")
        let parts = approval([Detail("App", "Mail"), Detail("Careful", "Not from the core"), careful]).parts
        #expect(parts.count == 1 && parts[0].map(\.isWarning) == [true, false, false] && parts[0][0].name == "Careful")
    }

    @Test func anEmptyApprovalHasOnePart() { #expect(approval([]).parts == [[]]) }

    /// The most that the core can send. It is cut on the main thread.
    @Test func cuttingIsQuick() {
        let rows = (0..<200).map { Detail("Field \($0)", String(repeating: "a\n", count: 500)) }
        let start = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
        let parts = approval(rows).parts
        let ms = Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) - start) / 1_000_000
        print(String(format: "CUT 200,000 characters into %d parts in %.1f ms", parts.count, ms))
        #expect(whole(parts) == rows && ms < 200, "about 25 ms here, without optimisation")
    }
}
