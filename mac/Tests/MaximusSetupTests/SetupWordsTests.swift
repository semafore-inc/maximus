import MaximusKit
import Testing

@testable import MaximusSetup

/// What setup says about where things go. It may say less than is true, and never more.
@MainActor @Suite struct SetupWordsTests {
    let host = PretendHost()

    private func words(_ passedOn: PassedOn, here: HeardHere = .later, seesPasswordFields: Bool = true) -> DataWords {
        DataWords(passedOn: passedOn, here: here, seesPasswordFields: seesPasswordFields)
    }

    private func all(_ words: DataWords) -> String { ([words.intro, words.onwardTitle, words.onward] + words.kept).joined(separator: " ") }

    /// The server can pass things on, and only the server knows.
    @Test(arguments: [PassedOn.notSaid, .nowhere, .service("models.example.com")]) func nothingPromisesThatItStaysAtTheServer(_ passedOn: PassedOn) {
        for here in HeardHere.allCases {
            let said = all(words(passedOn, here: here)).lowercased()
            #expect(!said.contains("nowhere else") && !said.contains("only to") && !said.contains("no one else") && !said.contains("nobody else"))
        }
    }

    @Test func aHostedModelIsNamed() {
        let words = words(.service("models.example.com"))
        #expect(words.onwardTitle == "This server uses a hosted model")
        #expect(words.onward == "It says that your requests and pictures of your screen go on to models.example.com. What happens to them there is up to that service, and Maximus cannot see it.")
    }

    @Test func aServerThatPassesNothingOnIsOnlyQuoted() {
        let words = words(.nowhere)
        #expect(words.onwardTitle == "This server says that it passes nothing on")
        #expect(words.onward == "It says that pictures and requests stay with it. Maximus cannot check that from your Mac.")
    }

    /// Before a connection, and with a server that does not say: both cases are named.
    @Test func withoutAnAnswerBothCasesAreSaid() {
        let words = words(.notSaid)
        #expect(words.onwardTitle == "From there, it depends on the server")
        #expect(words.onward == "A server that runs its own model keeps them. A server that uses a hosted model sends your requests and pictures of your screen on to that service. If the server says which one, Maximus names it here and in the bar.")
    }

    @Test func theIntroNamesTheServerAndNoOtherPromise() {
        #expect(words(.notSaid).intro == "This goes from your Mac to the server that you choose: pictures of your screen, what you say, what you type, and what happens meanwhile.")
    }

    @Test func soundIsOnlyPromisedWhereThisMacKeepsIt() {
        for here in HeardHere.allCases {
            let kept = words(.notSaid, here: here).kept
            #expect(kept.contains("The sound of your voice stays on your Mac. Only the text of what you say is sent.") == here.keepsSound)
        }
    }

    @Test func passwordFieldsAreOnlyPromisedAsFarAsTheyAreNoticed() {
        #expect(words(.notSaid).kept.contains("Maximus stops looking and listening as soon as you are in a password field."))
        #expect(words(.notSaid, seesPasswordFields: false).kept.contains("Maximus stops looking and listening when you are in a password field. Without Clicking allowed, it does not notice this in every app."))
    }

    @Test func whatIsKeptIsSaidForThisMacOnly() {
        let kept = words(.service("models.example.com")).kept
        #expect(kept.last == "Maximus does not save pictures or sound on your Mac. How long a server or a hosted model keeps them is up to whoever runs it.")
        #expect(kept.contains("Apps you hide are cut out before a picture leaves your Mac."))
    }

    // MARK: What the page takes

    private func model() -> SetupModel { SetupModel(host: host, store: MemoryProgress(), apps: PretendApps(), place: .installed) }

    @Test func thePageNamesTheServiceOfTheServerInUse() {
        host.settings.destination = .server(address: "maximus.example.com")
        (host.connection, host.passedOn) = (.connected, .service("models.example.com"))
        #expect(model().dataWords.onward.contains("go on to models.example.com"))
    }

    /// Where the person says yes to pictures all the time, before the first one is sent.
    @Test func theChoiceToLookAlwaysNamesEveryoneWhoGetsThePictures() {
        host.settings.destination = .server(address: "maximus.example.com")
        (host.connection, host.passedOn) = (.connected, .service("models.example.com"))
        #expect(model().alwaysWords.hasPrefix("Pictures of your screen go to maximus.example.com, and from there to models.example.com, before, between and during your requests."))
        host.passedOn = .nowhere
        #expect(model().alwaysWords.hasPrefix("Pictures of your screen go to maximus.example.com before, between and during your requests. This server says that it passes none of them on."))
        host.passedOn = .notSaid
        let unknown = model().alwaysWords
        #expect(unknown.hasPrefix("Pictures of your screen go to maximus.example.com before, between and during your requests. If that server uses a hosted model, they go on to that service."))
        for words in [unknown, model().dataWords.onward] { #expect(!words.contains("nowhere else") && !words.lowercased().contains("only to")) }
    }

    /// What one server said says nothing about the one that the page is about.
    @Test func theChoiceToLookAlwaysDoesNotSpeakForAnotherServer() {
        host.settings.destination = .server(address: "maximus.example.com")
        (host.connection, host.passedOn) = (.tryingAgain("The server does not answer"), .nowhere)
        #expect(model().alwaysWords.contains("If that server uses a hosted model"))
    }

    /// What one server said says nothing about another one.
    @Test func aServerThatIsOnlyBeingChosenIsNotSpokenFor() {
        host.settings.destination = .server(address: "maximus.example.com")
        (host.connection, host.passedOn) = (.connected, .nowhere)
        let model = model()
        model.address = "other.example.com"
        #expect(model.dataWords.onwardTitle == "From there, it depends on the server")
        model.address = "maximus.example.com"
        #expect(model.dataWords.onwardTitle == "This server says that it passes nothing on")
        host.settings.destination = .notChosen
        #expect(self.model().dataWords.onwardTitle == "From there, it depends on the server")
    }

    @Test(arguments: [ServerChoice.semafore, .mac, .mine]) func everyChoiceSaysThatAHostedModelGetsThemToo(_ choice: ServerChoice) {
        for here in HeardHere.allCases {
            let text = choice.text(sent: here.everythingSentFirst)
            #expect(text.contains("hosted model"), "\(choice)")
            #expect(!text.lowercased().contains("only"))
        }
    }
}
