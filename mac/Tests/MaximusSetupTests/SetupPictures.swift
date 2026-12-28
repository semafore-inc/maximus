import AppKit
import MaximusDemo
import MaximusKit
import MaximusLink
import MaximusSignIn
import SwiftUI

@testable import MaximusSetup

/// Pictures of every setup page, for people to look at. The pages draw themselves with made-up answers: no window is shown,
/// and nothing asks macOS or reads the screen.
@MainActor enum SetupPictures {
    struct Scene { let name: String, step: SetupStep, place: InstallPlace, prepare: (PretendHost, ProgressStoring) -> Void, then: (SetupModel, PretendHost) -> Void }

    private static func scene(
        _ name: String, _ step: SetupStep, place: InstallPlace = .installed, prepare: @escaping (PretendHost, ProgressStoring) -> Void = { _, _ in },
        then: @escaping (SetupModel, PretendHost) -> Void = { _, _ in }
    ) -> Scene { Scene(name: name, step: step, place: place, prepare: prepare, then: then) }

    private static func hearing(_ name: String, _ state: HearingFilesState, _ here: HeardHere = .later) -> Scene {
        scene("microphone-" + name, .microphone, prepare: { host, _ in
            host.settings.destination = .server(address: "maximus.example.com")
            host.fakes.states = [.screen: .allowed, .accessibility: .allowed, .microphone: .allowed]
            (host.hearing, host.heardHere) = (FakeHearingFiles(state), here)
        })
    }

    static let scenes: [Scene] = [
        scene("connect", .connect),
        scene("connect-this-mac", .connect, prepare: { host, _ in host.pretendLocal = PretendLocal() }),
        scene("connect-this-mac-no-key", .connect, prepare: { host, _ in
            host.pretendLocal = PretendLocal()
            host.problem = ModelDraft.noKey
        }, then: { model, _ in model.goOn() }),
        scene("connect-this-mac-own-model", .connect, prepare: { host, _ in host.pretendLocal = PretendLocal() }, then: { model, _ in
            model.draft.isOwn = true
            model.draft.own.address = "http://192.168.1.20:8000/v1"
        }),
        scene("connect-this-mac-refused", .connect, prepare: { host, _ in
            host.pretendLocal = PretendLocal(keys: ["openrouter"])
            host.settings.destination = .thisMac
            host.connection = .refused("OpenRouter does not take this key")
        }),
        scene("connect-hears-everything", .connect, prepare: { host, _ in host.heardHere = .everything }),
        scene("connect-in-download", .connect, place: .download),
        scene("connect-without-connection", .connect, prepare: { host, _ in host.canConnect = false }),
        scene("connect-mine", .connect, then: { model, _ in model.choice = .mine }),
        scene("connect-mine-hears-everything", .connect, prepare: { host, _ in host.heardHere = .everything }, then: { model, _ in model.choice = .mine }),
        scene("connect-problem", .connect, then: { model, host in
            model.choice = .mine
            model.address = "ws://my-server.example"
            host.problem = "Without encryption, others on the network could see your screen. Use an address that starts with wss://."
            model.goOn()
        }),
        scene("connect-refused", .connect, prepare: { host, _ in
            host.settings.destination = .server(address: "maximus.example.com")
            host.connection = .refused("The token was not accepted")
        }),
        scene("connect-own-model", .connect, prepare: { host, _ in
            host.settings.destination = .server(address: "maximus.example.com")
            (host.connection, host.passedOn) = (.connected, .nowhere)
        }),
        scene("connect-hosted-model", .connect, prepare: { host, _ in
            host.settings.destination = .thisMac
            (host.connection, host.passedOn) = (.connected, .service("models.example.com"))
        }),
        scene("connect-hosted", .connect, prepare: { host, _ in host.account = .pretend() }, then: { model, _ in model.choice = .semafore }),
        scene("connect-hosted-signing-in", .connect, prepare: { host, _ in host.account = .pretend(.signingIn) }, then: { model, _ in model.choice = .semafore }),
        scene("connect-hosted-signed-in", .connect, prepare: { host, _ in host.account = .pretend(.signedIn) }, then: { model, _ in model.choice = .semafore }),
        scene("connect-hosted-not-invited", .connect, prepare: { host, _ in
            host.account = .pretend(problem: ServiceProblem.notInvited.words)
        }, then: { model, _ in model.choice = .semafore }),
        scene("screen-ask", .screen),
        scene("screen-reopen", .screen, then: { model, _ in model.ask(.screen) }),
        scene("screen-allowed", .screen, prepare: { host, _ in
            host.settings.destination = .server(address: "maximus.example.com")
            host.fakes.states[.screen] = .allowed
        }),
        scene("screen-allowed-hosted", .screen, prepare: { host, _ in
            host.account = .pretend(.signedIn)
            host.settings.destination = .semafore
            host.fakes.states[.screen] = .allowed
        }),
        scene("screen-allowed-request", .screen, prepare: { host, _ in host.fakes.states[.screen] = .allowed }, then: { model, _ in model.looksAlways = false }),
        scene("screen-taken-back", .screen, prepare: { _, store in
            var progress = store.load()
            progress.allowed = [.screen]
            store.save(progress)
        }),
        scene("view-question", .screen, prepare: { host, _ in host.settings.finishedSetup = true }, then: { model, _ in model.askAboutView() }),
        scene("accessibility-ask", .accessibility),
        scene("accessibility-waiting", .accessibility, then: { model, _ in model.ask(.accessibility) }),
        scene("accessibility-taken-back", .accessibility, prepare: { _, store in
            var progress = store.load()
            progress.allowed = [.accessibility]
            store.save(progress)
        }),
        scene("accessibility-allowed", .accessibility, prepare: { host, _ in host.fakes.states[.accessibility] = .allowed }),
        scene("accessibility-step-shown", .accessibility, prepare: { host, _ in host.fakes.states[.accessibility] = .allowed }, then: { model, _ in model.showClick() }),
        scene("microphone-ask", .microphone),
        scene("microphone-refused", .microphone, prepare: { host, _ in host.fakes.states[.microphone] = .refused }),
        hearing("download", .missing(left: 707_000_000, of: 707_000_000)),
        hearing("go-on", .missing(left: 300_000_000, of: 707_000_000)),
        hearing("loading", .loading(done: 210_000_000, of: 707_000_000)),
        hearing("checking", .checking),
        hearing("ready", .ready, .everything),
        hearing("offline", .failed(.offline, left: 300_000_000)),
        hearing("no-space", .failed(.noSpace(needed: 1_450_000_000), left: 707_000_000)),
        hearing("damaged", .failed(.damaged, left: 700_000_000)),
        hearing("failed", .failed(.other, left: 300_000_000)),
        scene("ready-without-connection", .microphone, prepare: { host, _ in host.canConnect = false }),
        scene("ready-server-not-saved", .connect, then: { model, _ in
            model.choice = .mine
            model.address = "maximus.example.com"
            model.go(to: .microphone)
        }),
        scene("ready-without-screen", .microphone, prepare: { host, _ in host.settings.destination = .server(address: "maximus.example.com") }),
        scene("ready-to-type", .microphone, prepare: { host, _ in
            host.settings.destination = .server(address: "maximus.example.com")
            host.fakes.states = [.screen: .allowed, .accessibility: .allowed]
        }),
        scene("ready-to-speak", .microphone, prepare: { host, _ in
            host.settings.destination = .server(address: "maximus.example.com")
            host.fakes.states = [.screen: .allowed, .accessibility: .allowed, .microphone: .allowed]
        }),
    ]

    /// Gives the name of each picture that was saved.
    @discardableResult static func save(to folder: URL) -> [String] {
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var saved: [String] = []
        for (index, scene) in scenes.enumerated() {
            for (suffix, dark, size) in [("", false, TextSize.standard), ("-dark", true, .standard), ("-larger-text", false, .larger)] {
                let name = String(format: "setup-%02d-", index + 1) + scene.name + suffix + ".png"
                guard let data = draw(scene, dark: dark, size: size),
                    (try? data.write(to: folder.appendingPathComponent(name))) != nil
                else { continue }
                saved.append(name)
            }
        }
        return saved
    }

    static func model(_ scene: Scene, size: TextSize) -> SetupModel {
        let host = PretendHost(), store = MemoryProgress()
        host.settings.textSize = size
        scene.prepare(host, store)
        let apps = PretendApps(installed: ["com.apple.Passwords", "com.bitwarden.desktop", "com.apple.MobileSMS"])
        let model = SetupModel(host: host, store: store, apps: apps, place: scene.place)
        model.go(to: scene.step)
        scene.then(model, host)
        model.look()
        return model
    }

    private static func draw(_ scene: Scene, dark: Bool, size: TextSize) -> Data? {
        let view = NSHostingView(rootView: SetupView(model: model(scene, size: size)))
        view.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        view.sizingOptions = []
        // Never shown. It only gives the view a place to lay itself out in.
        let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        window.contentView = view
        window.setContentSize(NSSize(width: 800, height: size == .larger ? 860 : 690))
        view.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: bitmap)
        return bitmap.representation(using: .png, properties: [:])
    }
}
