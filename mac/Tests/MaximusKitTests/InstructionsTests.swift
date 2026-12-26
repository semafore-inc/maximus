import Foundation
import MaximusKit
import Testing

struct InstructionsTests {
    @Test func theCoreGetsThem() {
        var settings = AppSettings()
        #expect(settings.core["instructions"] == "")
        settings.instructions = "Use British spelling."
        #expect(settings.core["instructions"] == "Use British spelling.")
    }

    @Test func tooLongOnesAreNotCutButLeftOut() {
        var settings = AppSettings()
        let fits = String(repeating: "ä", count: Instructions.most)
        settings.instructions = " " + fits + "\n"
        #expect(settings.core["instructions"]?.string == fits, "blanks around them do not count")
        settings.instructions += "ab"
        #expect(settings.core["instructions"] == "")
        #expect(Instructions.excess(settings.instructions) == 3, "the line break counts now")
    }

    /// Text copied from a web page can end with one. The core counts it, so the app has to say that it is too long.
    @Test func anInvisibleCharacterCountsAsInTheCore() {
        #expect(Instructions.excess(String(repeating: "a", count: Instructions.most) + "\u{200B}") == 1)
        #expect(Instructions.excess(String(repeating: "a", count: Instructions.most) + "\u{A0}") == 0)
    }

    @Test func aFamilyCountsAsTheServerCounts() {
        let family = "👩‍👩‍👧"
        #expect(family.count == 1)
        #expect(Instructions.excess(String(repeating: family, count: Instructions.most / 5)) == 0)
        #expect(Instructions.excess(String(repeating: family, count: Instructions.most / 5 + 1)) == 5)
    }

    @Test func thePersonIsToldWhatBecomesOfThem() {
        let note = Instructions.note("")
        #expect(note.contains("asks you before"))
        #expect(note.contains("An older server ignores them"))
        #expect(note.contains("the model that it uses"))
        let long = String(repeating: "a", count: Instructions.most + 1)
        #expect(Instructions.note(long) == "This is 1 character too long. Until it is shorter, Maximus uses none of it.")
        #expect(Instructions.note(long + "a").hasPrefix("This is 2 characters too long."))
    }
}
