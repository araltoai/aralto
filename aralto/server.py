"""HTTP channel: the same assistant, reachable from a browser or a phone.

    python -m aralto serve --port 8765

Two routes: the page at `/`, and `POST /api/chat` with
`{"message": "...", "session": "..."}`. No framework, no build step.
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .assistant import Assistant
from .config import Config

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


def make_handler(config: Config) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "aralto/0.1"

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: dict) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json")

        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            if self.path in ("/", "/index.html"):
                path = os.path.join(WEB_DIR, "index.html")
                if not os.path.exists(path):
                    self._json(404, {"error": "web/index.html is missing"})
                    return
                with open(path, "rb") as fh:
                    self._send(200, fh.read(), "text/html; charset=utf-8")
                return
            if self.path == "/api/health":
                self._json(200, {"ok": True, "providers": list(config.providers)})
                return
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/api/chat":
                self._json(404, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid JSON"})
                return
            message = str(payload.get("message", "")).strip()
            if not message:
                self._json(400, {"error": "message is required"})
                return
            session = str(payload.get("session") or "web")
            assistant = Assistant(config, session=session)
            try:
                answer = assistant.ask(message, mode=payload.get("mode"))
                self._json(200, answer.as_dict())
            except Exception as exc:
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
            finally:
                assistant.close()

        def log_message(self, fmt: str, *args) -> None:  # keep the terminal readable
            if os.environ.get("ARALTO_HTTP_LOG"):
                super().log_message(fmt, *args)

    return Handler


def serve(config: Config, host: str = "127.0.0.1", port: int = 8765) -> None:
    httpd = ThreadingHTTPServer((host, port), make_handler(config))
    print(f"ARALTO listening on http://{host}:{port}  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
