import AVFoundation
import AppKit
import ApplicationServices
import MaximusKit

/// The three macOS permissions. Looking at them never asks for them: only a press on the setup page does.
@MainActor public final class SystemPermissions: PermissionAsking {
    public init() {}

    /// The name of the app's file, unless the app has a name in the person's language. Someone may have renamed it.
    public let appName: String = {
        let name = FileManager.default.displayName(atPath: Bundle.main.bundlePath)
        return name.hasSuffix(".app") ? String(name.dropLast(4)) : name
    }()

    public func state(_ permission: Permission) -> PermissionState {
        switch permission {
        case .screen: CGPreflightScreenCaptureAccess() ? .allowed : .notYet
        case .accessibility: AXIsProcessTrusted() ? .allowed : .notYet
        case .microphone:
            switch AVCaptureDevice.authorizationStatus(for: .audio) {
            case .authorized: .allowed
            case .notDetermined: .notYet
            default: .refused
            }
        }
    }

    public func ask(_ permission: Permission) {
        switch permission {
        case .screen: CGRequestScreenCaptureAccess()
        case .accessibility:
            // The constant is a global variable, which Swift 6 does not let us read here. This is its value.
            AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
        case .microphone: AVCaptureDevice.requestAccess(for: .audio) { @Sendable _ in }
        }
    }

    public func openSettings(_ permission: Permission) {
        let page =
            switch permission {
            case .screen: "Privacy_ScreenCapture"
            case .accessibility: "Privacy_Accessibility"
            case .microphone: "Privacy_Microphone"
            }
        guard let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(page)") else { return }
        NSWorkspace.shared.open(url)
    }
}
