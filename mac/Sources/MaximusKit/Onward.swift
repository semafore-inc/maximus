import Foundation


/// Whether the server passes pictures of the screen on to somebody else. Only the server can know.
public enum Onward: Equatable, Sendable {
    case notSaid
    case nowhere
    case service(String)

    static let longestName = 60

    init(_ field: JSONValue?) {
        switch field {
        case nil: self = .notSaid
        case false: self = .nowhere
        default:
            let name = field?.string.map(Self.clean) ?? ""
            self = .service(name.isEmpty ? "a hosted service" : name)
        }
    }

    /// The name stands in a sentence of Maximus, so it may not break the line or turn the writing round.
    private static func clean(_ name: String) -> String {
        let usable = name.unicodeScalars.filter {
            switch $0.properties.generalCategory {
            case .control, .format, .lineSeparator, .paragraphSeparator, .privateUse, .surrogate, .unassigned: false
            default: true
            }
        }
        return String(String.UnicodeScalarView(usable.prefix(longestName))).trimmingCharacters(in: .whitespaces)
    }

    /// Both names fit next to the eye in the bar up to this length. A name that is cut in the middle names nobody.
    static let longestPlace = 30

    /// Where pictures go, as short as it can be said: the server, and whoever it passes them on to, or that there is somebody.
    func place(_ destination: String) -> String {
        guard case .service(let name) = self else { return destination }
        let both = "\(destination) → \(name)"
        return both.count <= Self.longestPlace ? both : "\(destination) + 1 more"
    }

    /// What the bar says while pictures are sent.
    /// - Parameter core: the words of the core, which name the place and for how long.
    func words(core: String, view: Sending.View?, isHere: Bool) -> String {
        // "Sent to this Mac" says nothing to somebody who sits in front of it.
        if isHere {
            let start = "Maximus sees your screen \(view == .live ? "all the time" : "for this request"). "
            return switch self {
            case .notSaid: start + "Its server runs on this Mac"
            case .nowhere: start + "The pictures stay on this Mac"
            case .service(let name): start + "Pictures go from this Mac to \(name)"
            }
        }
        guard case .service(let name) = self else { return core }
        return "\(core). From there, pictures go to \(name)"
    }
}
