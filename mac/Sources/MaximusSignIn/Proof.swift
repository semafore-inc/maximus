import Foundation

/// The signature of one request (a web token with ES256). It works once, for this request, at this service.
enum Proof {
    static let seconds = 60

    static func make(for act: String, at service: HostedService, with key: any DeviceKey, now: Date) throws -> String {
        let start = Int(now.timeIntervalSince1970)
        let head = try json(["alg": "ES256", "typ": "JWT", "kid": key.device])
        let claims = try json([
            "aud": service.address, "act": act, "iat": start, "exp": start + seconds, "jti": Data.random(16).base64URL,
        ])
        let text = "\(head.base64URL).\(claims.base64URL)"
        return try "\(text).\(key.sign(Data(text.utf8)).base64URL)"
    }

    private static func json(_ value: [String: Any]) throws -> Data {
        try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys, .withoutEscapingSlashes])
    }
}
