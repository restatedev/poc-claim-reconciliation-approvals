# Serves the worklist page and passes /restate/* through to Restate's ingress unchanged (the
# ingress has no CORS settings, so the page needs a same-origin path). No logic, no task store.
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

INGRESS = os.environ.get("RESTATE_INGRESS", "http://localhost:8080")
RESTATE_UI = os.environ.get("RESTATE_UI", "http://localhost:9070/ui")  # as the browser sees it
PAGE = Path(__file__).with_name("index.html")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            return self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if self.path == "/config":
            cfg = {"restate_ui": RESTATE_UI}
            return self.reply(200, json.dumps(cfg).encode(), "application/json")
        self.proxy()

    def do_POST(self):
        self.proxy()

    def proxy(self):
        if not self.path.startswith("/restate/"):
            return self.reply(404, b"not found", "text/plain")
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
        headers = {k: v for k, v in self.headers.items() if k.lower() in ("content-type", "idempotency-key")}
        req = urllib.request.Request(INGRESS + self.path, body, headers, method=self.command)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                self.reply(resp.status, resp.read(), resp.headers.get("Content-Type", "application/json"))
        except urllib.error.HTTPError as e:
            self.reply(e.code, e.read(), "application/json")
        except (urllib.error.URLError, TimeoutError) as e:
            self.reply(502, json.dumps({"message": str(e)}).encode(), "application/json")

    def reply(self, code: int, data: bytes, ctype: str):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the page gave up waiting (it times out its own requests)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print("worklist UI on http://localhost:3000", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 3000), Handler).serve_forever()
