import MaximusKit
import MaximusSignIn

// Stand-ins for the tests and the pictures. None of them reaches the Mac.

@MainActor final class PretendHost: SetupHost {
    var settings = AppSettings()
    let fakes = FakePermissions()
    let practiceWindow = PretendPractice()
    var hasPractice = true
    var problem: String?
    private(set) var saved: (address: String, token: String)?
    var permissions: any PermissionAsking { fakes }
    var shortcutProblem: String?
    var canConnect = true
    var takesToken = true
    var account: Account?
    var connection: LinkState?
    var looksForUpdates: Bool? = true
    var practice: (any SetupPractice)? { hasPractice ? practiceWindow : nil }

    func change(_ change: (inout AppSettings) -> Void) { change(&settings) }
    func useServer(_ destination: Destination, token: String) -> String? {
        guard problem == nil else { return problem }
        if case .server(let address) = destination { saved = (address, token) }
        settings.destination = destination
        return nil
    }
    func openPractice() {}
    func openSettings() {}
    private(set) var finishes = 0
    func finished() { finishes += 1 }
}

@MainActor final class PretendPractice: SetupPractice {
    private(set) var plays = 0
    var isPlaying = false
    private(set) var stops = 0
    private(set) var finishedTasks = 0
    func play() {
        plays += 1
        isPlaying = true
    }
    func stop() {
        isPlaying = false
        stops += 1
    }
    func halt() { isPlaying = false }
    func finish() {
        isPlaying = false
        finishedTasks += 1
    }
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
