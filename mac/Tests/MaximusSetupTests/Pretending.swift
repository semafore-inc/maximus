import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusSignIn

@testable import MaximusSetup

// Stand-ins for the tests and the pictures. None of them reaches the Mac.

@MainActor final class PretendHost: SetupHost {
    var settings = AppSettings()
    let fakes = FakePermissions()
    var problem: String?
    private(set) var saved: (address: String, token: String)?
    var permissions: any PermissionAsking { fakes }
    var shortcutProblem: String?
    var canConnect = true
    var takesToken = true
    var account: Account?
    var connection: LinkState?
    var pretendLocal: PretendLocal?
    var local: (any LocalServing)? { pretendLocal }
    private(set) var used: [ModelDraft] = []
    var looksForUpdates: Bool? = true
    var hearing: (any HearingFilesLoading)?
    var heardHere = HeardHere.later
    var passedOn = PassedOn.notSaid

    func change(_ change: (inout AppSettings) -> Void) { change(&settings) }
    func useServer(_ destination: Destination, token: String) -> String? {
        guard problem == nil else { return problem }
        if case .server(let address) = destination { saved = (address, token) }
        settings.destination = destination
        return nil
    }
    func use(_ draft: ModelDraft) -> String? {
        guard problem == nil else { return problem }
        used.append(draft)
        (settings.model, settings.destination) = (draft.choice, .thisMac)
        return nil
    }
    private(set) var changes = 0
    func permissionsChanged() { changes += 1 }
    func openSettings() {}
    private(set) var finishes = 0
    func finished() { finishes += 1 }
}

struct PretendApps: AppFinding {
    var installed: [String] = []
    var names: [String: String] = ["com.bitwarden.desktop": "Bitwarden", "com.apple.MobileSMS": "Messages", "com.apple.Passwords": "Passwords"]
    func installed(_ id: String) -> FoundApp? {
        guard installed.contains(id) || names[id] != nil && !SensitiveApps.all.contains(where: { $0.id == id }) else { return nil }
        return FoundApp(id: id, name: names[id] ?? id)
    }
    func open() -> [FoundApp] { [FoundApp(id: "com.example.diary", name: "Diary")] }
}
