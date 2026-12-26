#!/bin/sh
# Checks an image of the server without a GPU before anybody else gets it.
#
#   server/deploy/check-image.sh IMAGE
set -eu
image=${1:?Give the name of an image}

wrong() {
    echo "WRONG    $1" >&2
    exit 1
}
about() { docker image inspect --format "$1" "$image"; }
inside() { docker run --rm --network none --read-only --cap-drop ALL --entrypoint "" "$image" "$@"; }

[ "$(about '{{.Os}}/{{.Architecture}}')" = linux/amd64 ] || wrong "it is not for linux/amd64"
[ "$(about '{{.Config.User}}')" = 65532:65532 ] || wrong "it does not run as an ordinary user"
[ "$(about '{{.Size}}')" -lt 400000000 ] || wrong "it is too big to hold only the server"
echo "ok       for linux/amd64, for an ordinary user, $(($(about '{{.Size}}') / 1000000)) MB"

# Names only, because this is public and the values would be too. GPG_KEY is the public mark of who released Python.
if about '{{range .Config.Env}}{{println .}}{{end}}' | cut -d= -f1 | grep -vx GPG_KEY | grep -iE 'key|token|secret|password'; then
    wrong "these settings do not belong in it"
fi
if docker history --no-trunc --format '{{.CreatedBy}}' "$image" | grep -qiE 'sk-or-|svc_|BEGIN [A-Z ]*PRIVATE KEY'; then
    wrong "a command that built it holds a key"
fi
echo "ok       no key in its settings or in the commands that built it"

# The packages of Python bring public certificates (.pem), and those stay.
found=$(inside find / -xdev '(' -path /proc -o -path /sys ')' -prune -o -type f \
    '(' -name '*.safetensors' -o -name '*.gguf' -o -name '.env*' -o -name 'id_*' -o -name '*.key' -o -name .git-credentials \
    -o -name .netrc ')' -print 2>/dev/null || true)
[ -z "$found" ] || wrong "these files do not belong in it: $found"
found=$(inside grep -rlE 'sk-or-v1-[0-9a-f]{16}|svc_[A-Za-z0-9]{20}|BEGIN [A-Z ]*PRIVATE KEY' /opt/maximus || true)
[ -z "$found" ] || wrong "these files hold a key: $found"
echo "ok       no weights, no keys and no files of a person"

if inside python3 -m maximus_hosting >/dev/null 2>&1; then wrong "it starts without being told who may enter"; fi
echo "ok       without settings it does not start"
