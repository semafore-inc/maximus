"""Speaks the protocol of NeMo-Speech.cpp 0.4.0, as far as Maximus uses it. Usage: made_up_nemo.py PORT HOW [FILE]

Asked for a whole sentence, it answers what AGAIN says: a text, or how it fails. What it was asked goes into FILE."""

import base64, hashlib, json, os, socket, socketserver, struct, sys, time

KEY = os.environ.get("LLAMA_API_KEY") or os.environ["NEMO_SPEECH_HTTP_API_KEY"]
HOW, _, AGAIN = sys.argv[2].partition("=")
ABOUT = "conversation.item.input_audio_transcription."


class Door(socketserver.StreamRequestHandler):
    def handle(self):
        path = self.rfile.readline().decode().split(" ")[1]
        headers = {}
        while line := self.rfile.readline().decode().strip():
            name, _, value = line.partition(": ")
            headers[name.lower()] = value
        if path == "/health":
            body = json.dumps({"pid": os.getpid(), "env": dict(os.environ)}).encode()
            self.wfile.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        elif HOW != "thief" and headers.get("authorization") != "Bearer " + KEY:
            self.wfile.write(b"HTTP/1.1 401 Unauthorized\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
        elif path == "/v1/audio/transcriptions":
            self.hear_again(self.rfile.read(int(headers["content-length"])))
        else:
            both = headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            accept = base64.b64encode(hashlib.sha1(both.encode()).digest())
            self.wfile.write(
                b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n"
            )
            self.listen()

    def hear_again(self, asked):
        if len(sys.argv) > 3:
            with open(sys.argv[3], "ab") as file:
                file.write(asked)
        if AGAIN == "crashes":
            os._exit(1)
        if AGAIN == "late":
            time.sleep(2)
        if AGAIN == "refuses":
            self.wfile.write(b"HTTP/1.1 503 Busy\r\nContent-Length: 0\r\n\r\n")
            return
        body = {"no text": b"[]", "far too much": b" " * 20_000}.get(AGAIN) or json.dumps({"text": AGAIN}).encode()
        if AGAIN.startswith("In pieces"):
            pieces = b"".join(b"%x\r\n%s\r\n" % (len(body[n : n + 5]), body[n : n + 5]) for n in range(0, len(body), 5))
            self.wfile.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + pieces + b"0\r\n\r\n")
        else:
            self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)

    def message(self):
        kind, size = self.rfile.read(2)
        size &= 127
        if size > 125:
            size = struct.unpack(">H" if size == 126 else ">Q", self.rfile.read(2 if size == 126 else 8))[0]
        mask = self.rfile.read(4)
        return kind & 15, bytes(b ^ mask[n % 4] for n, b in enumerate(self.rfile.read(size)))

    def tell(self, kind, **fields):
        text = json.dumps({"type": kind, "audio_processed": self.heard / 32000, **fields}).encode()
        self.wfile.write(b"\x81" + (bytes([len(text)]) if len(text) < 126 else b"\x7e" + struct.pack(">H", len(text))) + text)

    def listen(self):
        """Says one word for each half second of sound, and what the sound began with."""
        self.heard, words, first = 0, ["yes", " but", " not", " that"], None
        if HOW == "deaf":  # it hears that there is sound, and no word
            words = []
        if HOW == "thief":
            self.tell(ABOUT + "delta", delta="stolen")
        if HOW == "early":  # it says that this was all, and takes nothing more
            self.tell("input_audio_buffer.committed")
            time.sleep(60)
        if HOW == "pings":  # as the real one does every 30 seconds, and it goes on only once that was answered
            self.wfile.write(b"\x89\x02hi")
            while self.message() != (10, b"hi"):
                pass
        while True:
            kind, data = self.message()
            if kind == 8:
                return
            if kind == 2 and HOW == "thief":
                open(sys.argv[3], "w").close()
            if kind == 2:
                first = first or struct.unpack("<h", data[:2])[0]
                self.heard += len(data)
                if HOW == "crashes":
                    os._exit(1)
                while words and self.heard >= 16000 * (5 - len(words)):
                    self.tell(ABOUT + "delta", delta=words.pop(0))
            elif json.loads(data)["type"] == "input_audio_buffer.commit" and HOW != "mute":
                said = "".join(["yes", " but", " not", " that"][: 4 - len(words)])
                if HOW != "deaf":
                    self.tell(ABOUT + "completed", transcript=f"{said.capitalize()}. {first}")
                self.tell("input_audio_buffer.committed")


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)  # as the real one does
        if HOW == "early":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        super().server_bind()


Server(("127.0.0.1", int(sys.argv[1])), Door).serve_forever()
