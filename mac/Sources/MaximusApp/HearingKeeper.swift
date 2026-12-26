import MaximusHearing
import MaximusKit
import Observation

@MainActor protocol Openable: AnyObject {
    func open()
    func close()
}
extension LocalHearing: Openable {}

/// Runs the recogniser on this Mac while its files are there and the person wants the microphone. It takes about 420 MB of memory.
@MainActor final class HearingKeeper {
    private let recogniser: any Openable
    private let files: any HearingFilesLoading
    private let isWanted: () -> Bool
    private var isOpen = false

    /// - Parameter isWanted: reads something that can be observed.
    init(_ recogniser: any Openable, files: any HearingFilesLoading, isWanted: @escaping () -> Bool) {
        (self.recogniser, self.files, self.isWanted) = (recogniser, files, isWanted)
    }

    func follow() {
        let shouldRun = withObservationTracking {
            files.state == .ready && isWanted()
        } onChange: { [weak self] in
            Task { @MainActor in self?.follow() }
        }
        guard shouldRun != isOpen else { return }
        isOpen = shouldRun
        if shouldRun { recogniser.open() } else { recogniser.close() }
    }
}
