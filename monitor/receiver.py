"""Runs on the analyst PC, not inside the application stack. Point Splunk at events.jsonl."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import hmac
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import ssl
from feed import forward, stream

base = Path(__file__).resolve().parents[1]
folder = base / ".local"
cfg = json.loads((base / "infrastructure/lab.json").read_text())
key = "Bearer " + json.loads((folder / "credentials.json").read_text())["logs"]
out = logging.getLogger("logs")
out.setLevel(logging.INFO)
analysis = stream()
out.addHandler(
    RotatingFileHandler(
        folder / "events.jsonl", maxBytes=16_000_000, backupCount=3, encoding="utf-8"
    )
)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/events" or not hmac.compare_digest(
            self.headers.get("Authorization", ""), key
        ):
            return self.send_error(403)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size < 8000000:
            return self.send_error(413)
        batch = json.loads(self.rfile.read(size))
        for event in batch:
            msg = event.get("log", "")
            if any(
                k in msg.lower()
                for k in (
                    "password",
                    "cookie",
                    "bearer ",
                    "authorization:",
                    "postgresql://",
                    "redis://",
                    "token=",
                )
            ):
                continue
            out.info(json.dumps(event, ensure_ascii=False))
            forward(analysis, event)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    server = HTTPServer(
        (os.getenv("RECEIVER_BIND", "127.0.0.1"), cfg["log_port"]), Handler
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(folder / "pki/receiver.crt", folder / "pki/receiver.key")
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
