import Testing

@testable import MaximusKit

/// Names are compared as they are. A list of words that do not count would make one of "Delete Row" and "Delete".
struct NameFitTests {
    @Test(arguments: [
        ("Save", "Save", NameFit.exact), ("Save", " SAVE ", .exact), ("Über uns", "über uns", .exact), ("+", "+", .exact), ("保存", "保存", .exact),
        ("Save As…", "Save as", .whole), ("Save", "Save.", .whole), ("Settings…", "settings", .whole), ("Rename", "The one that says \"Rename\"", .whole),
        ("Öffnen", "Der Knopf „Öffnen“", .whole),
        ("check-in", "Check in", .whole), ("Zoom −", "zoom -", .whole), ("C#", "c#", .exact), ("Copy (2)", "copy 2", .whole),
        ("Save", "Save As…", .no), ("Save", "Click the Save button", .no), ("Weekly report", "Open Weekly report from Monday", .no),
        ("Zoom", "Zoom +", .no), ("Zoom +", "Zoom -", .no), ("C#", "C", .no), ("F", "F#", .no), ("100%", "100", .no), ("Send", "Save", .no),
        ("OK", "Look here", .no), ("+", "-", .no), ("", "Save", .no), ("", "", .no), ("Button", "Tab", .no),
    ]) func namesFit(_ label: String, _ words: String, _ fit: NameFit) {
        #expect(NameFit.of(label, in: words) == fit)
    }

    /// All of these are names of different things.
    @Test(arguments: [
        ("Copy Link", "Copy Image"), ("Insert Cell", "Insert Row"), ("Save Link", "Save Image"), ("Delete Row", "Delete"), ("New Tab", "New"),
        ("Open Menu", "Open Link"), ("Click", "Press"),
        ("Zeile löschen", "Zelle löschen"), ("Bild kopieren", "Link kopieren"), ("Zeile löschen", "Löschen"), ("Das Bild", "Die Zeile"),
        ("Copier le lien", "Copier l’image"), ("Supprimer la ligne", "Supprimer"), ("リンクをコピー", "画像をコピー"), ("行を削除", "削除"),
        ("Удалить строку", "Удалить"),
    ]) func otherNamesAreOtherThings(_ one: String, _ other: String) {
        for kinds in [[], ["button", "Taste"], ["menu item", "Menüobjekt"]] {
            #expect(NameFit.of(one, in: other, kinds: kinds) == .no)
            #expect(NameFit.of(other, in: one, kinds: kinds) == .no)
        }
    }

    /// macOS says what kind a thing is, in the language of the person as well.
    @Test(arguments: [
        ("Open", "Open button", "button"), ("Open button", "Open", "button"), ("Save", "button Save", "button"), ("OK", "OK button", "button"),
        ("Öffnen", "Taste Öffnen", "Taste"), ("Öffnen", "Öffnen-Taste", "Taste"), ("Ouvrir", "bouton Ouvrir", "bouton"), ("保存", "保存ボタン", "ボタン"),
        ("Remember me", "Remember me check box", "check box"), ("C#", "C# button", "button"),
    ]) func theKindThatMacOSSaysMayStandBesideTheName(_ label: String, _ words: String, _ kind: String) {
        #expect(NameFit.of(label, in: words, kinds: [kind]) == .withKind)
        #expect(NameFit.of(label, in: words, kinds: ["slider", ""]) == .no)
        #expect(NameFit.of(label, in: words) == .no)
    }

    @Test func theKindDoesNotHideAnotherSign() {
        #expect(NameFit.of("C", in: "C# button", kinds: ["button"]) == .no)
        #expect(NameFit.of("Zoom +", in: "Zoom - button", kinds: ["button"]) == .no)
    }

    /// Each question to another app takes time.
    @Test func theKindIsAskedOnlyIfItCouldDecide() {
        func fit(_ label: String, _ words: String) -> Bool {
            var isAsked = false
            func kinds() -> [String] {
                isAsked = true
                return []
            }
            _ = NameFit.of(label, in: words, kinds: kinds())
            return isAsked
        }
        #expect(!fit("Save", "Save") && !fit("Copy Link", "Copy Image") && !fit("Send", "Save") && fit("Save", "Save button"))
    }

    @Test(arguments: [
        ("the row Lisbon", ["row"], true), ("Lisbon row", ["row"], true), ("die Zeile Lisbon", ["row", "Zeile"], true), ("Lisbonの行", ["の行"], true),
        ("Lisbon", ["row"], false), ("the row", ["row"], false), ("the row Porto", ["row"], false), ("row of Lisbon", ["row"], false),
    ]) func wordsCanSpeakOfTheRow(_ words: String, _ kinds: [String], _ does: Bool) {
        #expect(NameFit.speaks(words, of: kinds, named: "Lisbon") == does)
    }
}
