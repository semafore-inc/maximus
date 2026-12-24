import Foundation
import MaximusDemo
import MaximusKit
import MaximusSetup
import MaximusUI
import MaximusUpdate

/// Joins setup to the rest of the app. Setup itself knows nothing about the windows, the server or the updates.
@MainActor final class SetupConnection: SetupHost {
    private let model: AppModel
    private let updates: Updates
    private let showPractice: () -> Void
    private let showSettings: () -> Void

    init(model: AppModel, updates: Updates, showPractice: @escaping () -> Void, showSettings: @escaping () -> Void) {
        self.model = model
        self.updates = updates
        self.showPractice = showPractice
        self.showSettings = showSettings
    }

    var settings: AppSettings { model.settings }
    func change(_ change: (inout AppSettings) -> Void) { model.change(change) }
    var permissions: any PermissionAsking { model.permissions }
    /// While the real computer is used, the same field says other things too.
    var shortcutProblem: String? { model.live == nil ? model.problem : nil }

    // There is no connection to a server in this version yet. With one, these ask AppModel.
    var canConnect: Bool { false }
    var takesToken: Bool { false }
    func useServer(_ destination: Destination, token: String) -> String? {
        model.change { $0.destination = destination }
        return nil
    }

    var practice: (any SetupPractice)? { model.demo.map(Practice.init) }
    func openPractice() {
        model.isMinimised = false
        showPractice()
    }
    func openSettings() { showSettings() }

    var looksForUpdates: Bool? {
        get { updates.looksDaily }
        set { updates.looksDaily = newValue }
    }
    func finished() { updates.start() }

    private final class Practice: SetupPractice {
        private let demo: Demo
        init(_ demo: Demo) { self.demo = demo }
        private var chapter: Chapter? { Story.chapters.first }
        func play() {
            halt()
            if let chapter { demo.server.play(chapter) }
        }
        func halt() { if isPlaying { demo.session.stop() } }
        var isPlaying: Bool { demo.server.isPlaying }
        var finishedTasks: Int { demo.server.finished.count }
        /// Another chapter begins with a stop, and one plays a stop for the person. Neither is a press of theirs.
        var stops: Int {
            guard demo.server.chapter?.id == chapter?.id else { return 0 }
            return demo.server.received.count { $0.track == "maximus.control" && $0.payload["event"]?.string == "stop" }
        }
    }
}

extension AppModel {
    /// What an update has to wait for.
    var doing: Doing {
        if session.approval != nil || session.isCapturing || [.on, .resting].contains(session.microphone) { return .working }
        return switch session.bar {
        case .idle, .failed: .nothing
        case .offline: .offline
        case .listening, .working, .review, .paused: .working
        }
    }
}
