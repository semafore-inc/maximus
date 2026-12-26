// A small stand-in for the app in test_update.py. It looks for an update at once, says yes to it, and writes down what
// happened. It has no window and asks macOS for nothing.
import AppKit
import Sparkle

/// The release script looks for the name of the client library in the program.
let connection = "14SemaforeClient"
let log = URL(fileURLWithPath: Bundle.main.object(forInfoDictionaryKey: "TestLog") as! String)

func write(_ line: String) {
    let handle = try! FileHandle(forWritingTo: log)
    handle.seekToEndOfFile()
    handle.write(Data((line.replacingOccurrences(of: "\n", with: " ") + "\n").utf8))
}

func end(_ line: String) -> Never {
    write(line)
    exit(0)
}

final class YesToAll: NSObject, SPUUserDriver {
    func show(_ request: SPUUpdatePermissionRequest, reply: @escaping (SUUpdatePermissionResponse) -> Void) {
        reply(SUUpdatePermissionResponse(automaticUpdateChecks: false, sendSystemProfile: false))
    }
    func showUserInitiatedUpdateCheck(cancellation: @escaping () -> Void) {}
    func showUpdateFound(with item: SUAppcastItem, state: SPUUserUpdateState, reply: @escaping (SPUUserUpdateChoice) -> Void) {
        write("found \(item.versionString)")
        reply(.install)
    }
    func showUpdateReleaseNotes(with data: SPUDownloadData) {}
    func showUpdateReleaseNotesFailedToDownloadWithError(_ error: any Error) {}
    func showUpdateNotFoundWithError(_ error: any Error, acknowledgement: @escaping () -> Void) { end("nothing new") }
    func showUpdaterError(_ error: any Error, acknowledgement: @escaping () -> Void) {
        var error = error as NSError, words = "\(error.code) \(error.localizedDescription)"
        while let inner = error.userInfo[NSUnderlyingErrorKey] as? NSError {
            words += " | \(inner.code) \(inner.localizedDescription)"
            error = inner
        }
        end("refused \(words)")
    }
    func showDownloadInitiated(cancellation: @escaping () -> Void) {}
    func showDownloadDidReceiveExpectedContentLength(_ length: UInt64) {}
    func showDownloadDidReceiveData(ofLength length: UInt64) {}
    func showDownloadDidStartExtractingUpdate() { write("downloaded") }
    func showExtractionReceivedProgress(_ progress: Double) {}
    func showReady(toInstallAndRelaunch reply: @escaping (SPUUserUpdateChoice) -> Void) { reply(.install) }
    func showInstallingUpdate(withApplicationTerminated isOver: Bool, retryTerminatingApplication: @escaping () -> Void) {}
    func showUpdateInstalledAndRelaunched(_ isRelaunched: Bool, acknowledgement: @escaping () -> Void) { acknowledgement() }
    func dismissUpdateInstallation() {}
}

write("started \(Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion")!) \(connection)")
if CommandLine.arguments.contains("--only-start") { exit(0) }
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let updater = SPUUpdater(hostBundle: .main, applicationBundle: .main, userDriver: YesToAll(), delegate: nil)
// Sparkle would look by itself at once, and says nothing about the result of that.
updater.automaticallyChecksForUpdates = false
do { try updater.start() } catch { end("cannot look: \(error)") }
DispatchQueue.main.async { updater.checkForUpdates() }
app.run()
