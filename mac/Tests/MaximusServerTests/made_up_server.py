"""Stands in for the Python inside the app. It takes the same arguments and gives the same answers, and needs no package.

The key decides what happens. What it was given goes to the file in MADE_UP_RECORD, one line for each start.
"""

import http.server
import json
import os
import sys
import threading
import time

port = int(sys.argv[sys.argv.index("--port") + 1])
token = sys.stdin.readline().rstrip("\n")
key = sys.stdin.readline().rstrip("\n")
with open(os.environ["MADE_UP_RECORD"], "a") as record:
    record.write(json.dumps({"arguments": sys.argv[1:], "key": key, "token": token, "environment": dict(os.environ), "pid": os.getpid()}) + "\n")

if key == "refused":
    print("a line before", file=sys.stderr)
    print("maximus-server: the service does not take this key", file=sys.stderr)
    sys.exit(2)
if key == "silent":
    sys.exit(3)
if key == "never":
    time.sleep(600)


class Answers(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def log_message(self, *_):
        pass


if key == "short":
    threading.Timer(0.3, lambda: os._exit(1)).start()
print("it runs", file=sys.stderr, flush=True)
http.server.HTTPServer(("127.0.0.1", port), Answers).serve_forever()
