"""Trusted local operator console, sharing the same serial action order as the CLI."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from .domain import POIS
from .engine import Engine


class PanelServer(ThreadingHTTPServer):
    def __init__(self, port):
        self.engine = Engine()
        self.lock = Lock()
        self.html = Path(__file__).with_name("panel.html").read_bytes()
        super().__init__(("127.0.0.1", port), Handler)

    def snapshot(self):
        engine = self.engine
        rows = engine.events_since(max(0, engine.sequence - 60))
        return {
            "state": engine.observe(), "seat": engine.speaker, "seq": engine.sequence,
            "tick": engine.tick, "pois": POIS,
            "events": [row for row in rows if row["kind"] != "input"][-20:],
        }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # The console state and its event list hold all user-facing diagnostics.
        pass

    def _send(self, status, content, mime="application/json; charset=utf-8"):
        if not isinstance(content, bytes):
            content = json.dumps(content, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(content)

    def _local(self):
        host = self.headers.get("Host", "")
        port = self.server.server_port
        local_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            local_hosts.update(("127.0.0.1", "localhost"))
        if host not in local_hosts or self.headers.get("Origin") not in (None, "http://" + host):
            self._send(403, {"error": "仅接受本地同源请求"})
            return False
        return True

    def do_GET(self):
        if not self._local():
            return
        if self.path == "/":
            self._send(200, self.server.html, "text/html; charset=utf-8")
        elif self.path == "/api/panel":
            with self.server.lock:
                panel = self.server.snapshot()
            self._send(200, panel)
        elif self.path == "/favicon.ico":
            self._send(204, b"")
        else:
            self._send(404, {"error": "路径不存在"})

    def do_POST(self):
        if not self._local():
            return
        if self.path != "/api/action":
            return self._send(404, {"error": "路径不存在"})
        if self.headers.get_content_type() != "application/json":
            return self._send(415, {"error": "需要 application/json"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= 16384:
                return self._send(413, {"error": "动作长度须在 1–16384 字节内"})
            action = json.loads(self.rfile.read(length).decode("utf-8"))
            with self.server.lock:
                reply = self.server.engine.apply(action)
                panel = self.server.snapshot()
        except (ValueError, RecursionError) as err:
            return self._send(400, {"error": str(err)})
        self._send(200, {"reply": reply, "panel": panel})


def serve(port=8765):
    with PanelServer(port) as server:
        print(f"本地中控 http://127.0.0.1:{server.server_port}/  ·  Ctrl+C 退出", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

