import CoreGraphics
import Foundation
import os

/// Marks the events Maximus makes, so its own input is never taken for the person's, and is never accepted by
/// Maximus's own windows.
public enum OwnEvents {
    public static let tag: Int64 = 0x4D41_5849_4D55

    public static func isOwn(_ event: CGEvent) -> Bool { event.getIntegerValueField(.eventSourceUserData) == tag }

    /// macOS says when there was any input, but not whose it was.
    private static let sentAt = OSAllocatedUnfairLock<Double?>(initialState: nil)
    public static func noteSent() { sentAt.withLock { $0 = ProcessInfo.processInfo.systemUptime } }
    /// Seconds since Maximus last sent any. Nothing if it never did.
    public static var sentAgo: Double? { sentAt.withLock { $0 }.map { ProcessInfo.processInfo.systemUptime - $0 } }
}
