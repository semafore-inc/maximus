# Makes a certificate of our own for signing apps. keys.sh makes the one of the released app with it, and make-app.sh one that
# is only for this Mac. Leaves signing.p12 and signing-password.txt, and puts the SHA-1 of the certificate into $certificate.

make_certificate() { # <folder> <name>
  # The LibreSSL of macOS, because "security" cannot open what newer ones write.
  openssl=/usr/bin/openssl
  cat > "$1/certificate.cnf" <<CONFIG
[req]
distinguished_name = name
x509_extensions = use
prompt = no
[name]
CN = $2 (not from Apple)
[use]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
CONFIG
  "$openssl" rand -hex 32 > "$1/signing-password.txt"
  "$openssl" req -x509 -newkey rsa:3072 -sha256 -nodes -days 10950 -config "$1/certificate.cnf" \
    -keyout "$1/signing.key" -out "$1/signing.pem" 2> /dev/null || fail "the certificate could not be made"
  "$openssl" pkcs12 -export -inkey "$1/signing.key" -in "$1/signing.pem" -name "$2" \
    -passout "file:$1/signing-password.txt" -out "$1/signing.p12" || fail "the certificate could not be packed"
  certificate="$("$openssl" x509 -in "$1/signing.pem" -outform der | shasum -a 1 | cut -c 1-40 | tr a-f A-F)"
  rm "$1/signing.key" "$1/signing.pem" "$1/certificate.cnf"
}
