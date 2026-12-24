import CMaximusCore
import Foundation
import MaximusKit

/// The Rust core from `core/`, through the C interface in the contract.
///
/// The practice window and the tests use it too, so it gives no way to real input. Only `Live` can do that.
public final class RustCore: Core {
    private let handle: OpaquePointer?

    public init(settings: JSONValue = [:]) { handle = settings.text.withCString { maximus_core_new($0) } }

    deinit { maximus_core_free(handle) }

    /// An empty answer cannot be read, so the session ends everything and offers a restart.
    public func handle(_ eventJSON: String, nowMs: UInt64) -> String {
        guard let handle, let reply = eventJSON.withCString({ maximus_core_handle(handle, $0, nowMs) }) else { return "" }
        defer { maximus_string_free(reply) }
        return String(cString: reply)
    }
}
