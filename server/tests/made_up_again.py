"""A made-up program that hears a whole recording, over the same HTTP as llama.cpp's server and NeMo-Speech.cpp."""

import contextlib
import json
import threading
import time
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class MadeUpAgain:
    """Answers with ``text`` after ``seconds``."""

    def __init__(self, text="", *, seconds=0.0, status=200, body=None, key=None):
        self.text, self.seconds, self.status, self.body, self.key = text, seconds, status, body, key
        self.asked = []  # the fields of each question
        self.left = threading.Event()  # nobody waits for the answer any more

    @contextlib.contextmanager
    def running(self):
        """Gives its address."""
        made_up = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                head = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
                parts = BytesParser(policy=HTTP).parsebytes(head + raw).iter_parts()
                fields = {
                    part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                    for part in parts
                }
                made_up.asked.append({"path": self.path, **fields})
                time.sleep(made_up.seconds)
                if "model" in fields:  # as NeMo-Speech.cpp does with a name that it does not know
                    made_up.status = 404
                allowed = made_up.key is None or self.headers.get("Authorization") == f"Bearer {made_up.key}"
                body = (
                    made_up.body if made_up.body is not None else json.dumps({"text": made_up.text}).encode()
                )
                try:
                    self.send_response(made_up.status if allowed else 401)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    self.wfile.flush()
                    if made_up.seconds and self.connection.recv(1) == b"":
                        made_up.left.set()
                except OSError:
                    made_up.left.set()

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1"
        finally:
            server.shutdown()
            server.server_close()
