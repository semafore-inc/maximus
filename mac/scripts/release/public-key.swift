// Reads the private update key from standard input and prints the public one that belongs to it.
import CryptoKit
import Foundation

let typed = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
guard let seed = Data(base64Encoded: typed.trimmingCharacters(in: .whitespacesAndNewlines)), seed.count == 32,
    let key = try? Curve25519.Signing.PrivateKey(rawRepresentation: seed)
else {
    FileHandle.standardError.write(Data("The update key is not a key that Sparkle's generate_keys made.\n".utf8))
    exit(1)
}
print(key.publicKey.rawRepresentation.base64EncodedString())
