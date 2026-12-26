import CoreAudio
import Foundation
import MaximusKit

/// Asks macOS which programs play sound, and where it comes out. It hears nothing of the sound, and needs no permission.
///
/// A program that keeps its sound open counts as playing, also in silence. macOS does not tell the difference without recording it.
@MainActor public final class Speakers: SoundLooking {
    struct Output: Equatable {
        let id: AudioObjectID
        let isRunning: Bool
        let isHeadphones: Bool
        /// Sound that is over for macOS comes out of it for seconds more, so nobody knows when it is quiet.
        var isLate = false
    }

    /// Calls to the sound system can hang, so they have a thread of their own.
    private let queue = DispatchQueue(label: "maximus.speakers", qos: .userInitiated)

    public init() {}

    public func look(_ reply: @escaping @MainActor (Bool) -> Void) {
        queue.async {
            let isAloud = Self.isAloud(outputs: Hardware.outputs(), playing: Hardware.playing)
            Task { @MainActor in reply(isAloud) }
        }
    }

    /// - Parameters:
    ///   - playing: the outputs of the programs that play sound, without Maximus. Nothing if macOS does not tell, as before 14.2. Only asked for if it can change the answer, because it takes several milliseconds.
    nonisolated static func isAloud(outputs: [Output]?, playing: () -> [AudioObjectID]?) -> Bool {
        guard let outputs, !outputs.contains(where: \.isLate) else { return true }
        guard outputs.contains(where: { $0.isRunning && !$0.isHeadphones }) else { return false }
        // A device runs for its microphone too, and for Maximus itself.
        guard let playing = playing() else { return true }
        return playing.contains { id in outputs.first { $0.id == id }?.isHeadphones != true }
    }

    /// Whether only the person hears it. Whatever does not say so counts as a loudspeaker, such as most wireless ones, screens and
    /// devices that pass sound on. A loudspeaker in the socket for headphones looks like headphones.
    nonisolated static func isHeadphones(terminals: [UInt32], source: UInt32?) -> Bool {
        if let source, source == code("hdpn") { return true }
        // By the names that Core Audio has, and by those of USB: headphones, and a headset with its microphone.
        let known: Set<UInt32> = [kAudioStreamTerminalTypeHeadphones, 0x0302, 0x0402]
        return !terminals.isEmpty && terminals.allSatisfy(known.contains)
    }

    nonisolated static func code(_ name: String) -> UInt32 { name.utf8.reduce(0) { $0 << 8 | UInt32($1) } }
}

/// Reads properties of Core Audio. It never opens a device.
private enum Hardware {
    private static let system = AudioObjectID(kAudioObjectSystemObject)

    /// Nothing if macOS does not answer.
    static func outputs() -> [Speakers.Output]? {
        let chosen = number(system, kAudioHardwarePropertyDefaultOutputDevice)
        return list(system, kAudioHardwarePropertyDevices)?.compactMap { device in
            // One that went away meanwhile has no kind either. Any other that does not answer may be playing.
            let kind = number(device, kAudioDevicePropertyTransportType)
            guard let streams = list(device, kAudioDevicePropertyStreams, kAudioObjectPropertyScopeOutput) else {
                return kind == nil ? nil : Speakers.Output(id: device, isRunning: true, isHeadphones: false)
            }
            guard !streams.isEmpty else { return nil }
            return Speakers.Output(
                id: device, isRunning: number(device, kAudioDevicePropertyDeviceIsRunningSomewhere) != 0,
                isHeadphones: Speakers.isHeadphones(
                    terminals: streams.map { number($0, kAudioStreamPropertyTerminalType) ?? 0 },
                    source: number(device, kAudioDevicePropertyDataSource, kAudioObjectPropertyScopeOutput)),
                isLate: kind == kAudioDeviceTransportTypeAirPlay && device == chosen)
        }
    }

    /// The outputs of every program that plays sound.
    static func playing() -> [AudioObjectID]? {
        guard #available(macOS 14.2, *), let programs = list(system, kAudioHardwarePropertyProcessObjectList) else { return nil }
        let own = UInt32(bitPattern: getpid())
        // One that has ended meanwhile has no number. Any other that does not answer may be playing.
        return programs.filter { program in
            guard let number = number(program, kAudioProcessPropertyPID), number != own else { return false }
            return self.number(program, kAudioProcessPropertyIsRunningOutput) != 0
        }
            // A program that does not say where counts as a loudspeaker.
            .flatMap { program in
                let devices = list(program, kAudioProcessPropertyDevices, kAudioObjectPropertyScopeOutput) ?? []
                return devices.isEmpty ? [AudioObjectID(kAudioObjectUnknown)] : devices
            }
    }

    private static func number(
        _ object: AudioObjectID, _ selector: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal
    ) -> UInt32? {
        var address = AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
        var value: UInt32 = 0, size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr ? value : nil
    }

    private static func list(
        _ object: AudioObjectID, _ selector: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal
    ) -> [AudioObjectID]? {
        var address = AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(object, &address, 0, nil, &size) == noErr else { return nil }
        var values = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(object, &address, 0, nil, &size, &values) == noErr else { return nil }
        return Array(values.prefix(Int(size) / MemoryLayout<AudioObjectID>.size))
    }
}
