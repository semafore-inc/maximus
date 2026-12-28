import MaximusRustCore

/// Which core this copy was built with, as the core itself says it. For the About section of the settings.
public enum CoreRevision {
    public static var said: String { RustCore.revision }
}
