import CMaximusCore
import Foundation
import MaximusKit

/// Proof that the real safety core is deciding. Real input cannot be created without one, and only `RustCore` can
/// make one, so neither the stand-in core nor a test can reach the person's mouse and keyboard.
public struct RealInputPermit: Sendable {
    fileprivate init() {}
}

public enum RustCoreError: Error, Equatable {
    /// This build has no `.core/libmaximus_core.a`. See mac/README.md.
    case notLinked
    case didNotStart
}

/// The Rust core from `core/`, through the C interface in the contract.
public final class RustCore: Core {
    public static let isLinked: Bool = {
        #if MAXIMUS_RUST_CORE
            true
        #else
            false
        #endif
    }()

    public let permit = RealInputPermit()
    private let handle: OpaquePointer

    public init(settings: JSONValue) throws {
        #if MAXIMUS_RUST_CORE
            guard let handle = settings.text.withCString({ maximus_core_new($0) }) else {
                throw RustCoreError.didNotStart
            }
            self.handle = handle
        #else
            throw RustCoreError.notLinked
        #endif
    }

    deinit {
        #if MAXIMUS_RUST_CORE
            maximus_core_free(handle)
        #endif
    }

    public func handle(_ eventJSON: String, nowMs: UInt64) -> String {
        #if MAXIMUS_RUST_CORE
            guard let reply = eventJSON.withCString({ maximus_core_handle(handle, $0, nowMs) }) else { return "" }
            defer { maximus_string_free(reply) }
            return String(cString: reply)
        #else
            return ""
        #endif
    }
}
