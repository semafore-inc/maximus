# The live server in the app, with a Python of its own. assemble.sh copies it in, sign.sh signs it. build-server.sh makes it.

servers="Contents/Resources/Server"

# One for each kind of Mac that the program runs on.
add_server() { # <program> <app>
  mkdir -p "$2/$servers"
  for kind in $(lipo -archs "$1"); do
    made="$here/.server/$kind"
    [ -x "$made/bin/python3.13" ] || {
      echo "The server for $kind is missing. Run this first: scripts/build-server.sh $kind" >&2
      return 1
    }
    ditto "$made" "$2/$servers/$kind"
  done
}

# Every program and library of the server, as a pattern for grep -E. Another one stops the release until somebody has looked at it.
server_parts='^Contents/Resources/Server/(arm64|x86_64)/(bin/python3\.13|lib/python3\.13/(lib-dynload/[A-Za-z0-9_]+\.cpython-313-darwin\.so|site-packages/(websockets/speedups\.cpython-313-darwin\.so|semafore/_native\.abi3\.so)))$'

sign_server() { # <app> <options for all...>
  whole="$1"
  shift
  find "$whole/$servers" -type f -name '*.so' -print > "$work/server-parts"
  while IFS= read -r part; do
    sign_one "$@" "$part" < /dev/null
  done < "$work/server-parts"
  for one in "$whole/$servers"/*/bin/python3.13; do
    sign_one "$@" --entitlements "$here/App/Python.entitlements" "$one"
  done
}
