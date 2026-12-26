"""Gives out the files of a folder like the pages with the downloads. Usage: made_up_page.py FOLDER HOW. Prints its port."""

import http.server, os, sys, time

FOLDER, HOW = sys.argv[1:]


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open(os.path.join(FOLDER, os.path.basename(self.path)), "rb") as file:
            data = file.read()
        with open(os.path.join(FOLDER, "asked"), "a") as asked:
            asked.write(f"{os.path.basename(self.path)} {self.headers.get('Range', 'all')}\n")
        begin = 0
        if HOW != "whole" and (wanted := self.headers.get("Range")):
            begin = int(wanted.removeprefix("bytes=").removesuffix("-"))
        self.send_response(206 if begin else 200)
        if begin:
            self.send_header("Content-Range", f"bytes {begin}-{len(data) - 1}/{len(data)}")
        self.send_header("Content-Length", str(len(data) - begin))
        self.end_headers()
        if HOW == "slow":
            self.wfile.write(data[begin : begin + 1000])
            time.sleep(30)
        if HOW == "steady":
            while begin < len(data) - 4000:
                self.wfile.write(data[begin : begin + 4000])
                begin += 4000
                time.sleep(0.005)
        self.wfile.write(data[begin:])

    def log_message(self, *_):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
print(server.server_port, flush=True)
server.serve_forever()
