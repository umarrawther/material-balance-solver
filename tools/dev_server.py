"""Development server: serves the site and answers the page's requests with the real Python solver.

    python tools/dev_server.py            then open http://localhost:8000/web/?backend=http

The live site runs the same Python inside the browser with Pyodide. This
server lets the page and the browser tests run without downloading Pyodide.
"""

import json
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mbsolver import api  # noqa: E402


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # keep test output quiet
        pass

    def _send(self, body: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj) -> None:
        self._send(json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/examples":
            return self._json(api.examples_list())
        if url.path == "/api/example":
            return self._json(api.example_dict(parse_qs(url.query)["id"][0]))
        return super().do_GET()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        path = urlsplit(self.path).path
        if path == "/api/solve":
            return self._json(api.solve_dict(json.loads(body)))
        if path == "/api/excel":
            return self._json(api.excel_bytes_to_dict(body))
        if path == "/api/template":
            process = json.loads(body or b"{}") or None
            return self._send(api.template_bytes(process),
                              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.send_error(404)


def make_server(port: int = 8000) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(ROOT)))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"Open http://localhost:{port}/web/?backend=http")
    make_server(port).serve_forever()
