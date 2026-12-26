#!/bin/sh
# Checks an image of the server without a GPU before anybody else gets it. It has to be built from the commit that is
# checked out here, because each file of ours in it is compared with that commit.
#
#   server/deploy/check-image.sh IMAGE
set -eu
image=${1:?Give the name of an image}
repository=$(cd "$(dirname "$0")/../.." && pwd)

wrong() {
    echo "WRONG    $1" >&2
    exit 1
}
about() { docker image inspect --format "$1" "$image"; }
# As root, because a file that an ordinary user may not read could hold something, too.
inside() { docker run --rm --network none --read-only --user 0:0 --entrypoint "" "$image" "$@"; }

# Every check below looks for something and is glad to find nothing. So first: does looking work at all?
[ "$(inside sh -c 'echo it works')" = "it works" ] || wrong "nothing can be run in it here, so nothing was checked"

[ "$(about '{{.Os}}/{{.Architecture}}')" = linux/amd64 ] || wrong "it is not for linux/amd64"
[ "$(about '{{.Config.User}}')" = 65532:65532 ] || wrong "it does not run as an ordinary user"
size=$(about '{{.Size}}') || wrong "it does not say how big it is"
[ "$size" -lt 400000000 ] || wrong "it is too big to hold only the server"
echo "ok       for linux/amd64, for an ordinary user, $((size / 1000000)) MB"

# Names only, because this is public and the values would be too. GPG_KEY is the public mark of who released Python.
settings=$(about '{{range .Config.Env}}{{println .}}{{end}}') || wrong "it does not show its settings"
if echo "$settings" | cut -d= -f1 | grep -vx GPG_KEY | grep -iE 'key|token|secret|password'; then
    wrong "these settings do not belong in it"
fi
history=$(docker history --no-trunc --format '{{.CreatedBy}}' "$image") || wrong "it does not show how it was built"
if echo "$history" | grep -qiE 'sk-or-|svc_|BEGIN [A-Z ]*PRIVATE KEY'; then
    wrong "a command that built it holds a key"
fi
echo "ok       no key in its settings or in the commands that built it"

# The packages of Python bring public certificates (.pem), and those stay.
found=$(inside find / -xdev '(' -path /proc -o -path /sys -o -path /dev ')' -prune -o -type f \
    '(' -name '*.safetensors' -o -name '*.gguf' -o -name '.env*' -o -name 'id_*' -o -name '*.key' -o -name .git-credentials \
    -o -name .netrc ')' -print) || wrong "its files could not be listed"
[ -z "$found" ] || wrong "these files do not belong in it: $found"
# grep ends with 1 if it finds nothing, and with 2 if it could not look.
holding() { inside sh -c 'grep -rlE "$1" /opt/maximus /etc /root /home /tmp; [ $? -le 1 ]' look "$1"; }
found=$(holding 'sk-or-v1-[0-9a-f]{16}|svc_[A-Za-z0-9]{20}|BEGIN [A-Z ]*PRIVATE KEY') || wrong "its files could not be read"
[ -z "$found" ] || wrong "these files hold a key: $found"
found=$(holding '/Users/[A-Za-z]|/home/[A-Za-z]') || wrong "its files could not be read"
[ -z "$found" ] || wrong "these files name the folder of a person: $found"
echo "ok       no weights, no keys and no files or folders of a person"

# What is not ours comes from the base image and the packages, which the Dockerfile and requirements.lock name by hash.
sums=$(inside sh -c 'cd /opt/maximus && find . -type f -exec sha256sum {} +') || wrong "its files could not be compared"
count=0
while read -r sum file; do
    case $file in
    ./src/maximus_server/*) ours=server/${file#./} ;;
    ./src/maximus_hosting/*) ours=server/deploy/${file#./} ;;
    ./models/*) ours=server/deploy/${file#./} ;;
    *) wrong "nobody knows where this file comes from: $file" ;;
    esac
    same=$(git -C "$repository" cat-file blob "HEAD:$ours" 2>/dev/null | sha256sum | cut -d' ' -f1)
    [ "$sum" = "$same" ] || wrong "this file is not the one of the commit: $file"
    count=$((count + 1))
done <<EOF
$sums
EOF
[ "$count" -gt 20 ] || wrong "it does not hold the server"
echo "ok       each of its $count files of ours is the one of this commit"

code=0
said=$(inside python3 -m maximus_hosting 2>&1) || code=$?
[ "$code" = 2 ] && echo "$said" | grep -q MAXIMUS_ENTRY || wrong "without being told who may enter, it does not refuse to start"
echo "ok       without settings it does not start"
