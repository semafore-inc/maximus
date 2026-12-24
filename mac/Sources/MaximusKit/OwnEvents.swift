import CoreGraphics

/// Marks the events Maximus makes, so its own input is never taken for the person's, and is never accepted by
/// Maximus's own windows.
public enum OwnEvents {
    public static let tag: Int64 = 0x4D41_5849_4D55

    public static func isOwn(_ event: CGEvent) -> Bool { event.getIntegerValueField(.eventSourceUserData) == tag }
}
