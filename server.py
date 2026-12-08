"""Web UI for Doc AI.

Serves a small chat page backed by doc_ai.Document. The document is chosen
with the DOC_PATH environment variable (default: samples/quarterly_brief.txt).
Answers come from the extractive engine unless OPENAI_API_KEY is set.

Run:  python doc_ai.py serve     (port 8020, or $PORT)
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import doc_ai

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"


def load_document() -> doc_ai.Document:
    path = Path(os.environ.get("DOC_PATH", str(ROOT / "samples" / "quarterly_brief.txt")))
    return doc_ai.Document.from_path(path)


DOC = load_document()


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DocAI/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send_json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str):
        if not path.exists():
            self._send_json(404, {"error": "not found"})
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/meta":
            self._send_json(200, {
                "name": DOC.name,
                "chars": len(DOC.text),
                "sentences": len(DOC.sentences),
                "chunks": len(DOC.chunks),
            })
        elif parsed.path == "/api/summary":
            raw = parse_qs(parsed.query).get("n", ["5"])[0]
            try:
                n = max(1, min(20, int(raw)))
            except ValueError:
                n = 5
            self._send_json(200, {"sentences": DOC.summarize(n)})
        elif parsed.path in ("/", "/index.html"):
            self._send_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        elif parsed.path == "/app.js":
            self._send_file(STATIC_DIR / "app.js", "text/javascript; charset=utf-8")
        elif parsed.path == "/style.css":
            self._send_file(STATIC_DIR / "style.css", "text/css; charset=utf-8")
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/api/ask":
            self._send_json(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except (ValueError, UnicodeDecodeError):
            body = {}
        question = str(body.get("question", "")).strip()
        if not question:
            self._send_json(400, {"error": "question is required"})
            return
        self._send_json(200, doc_ai.answer_question(DOC, question))


def make_server(port: int) -> QuietServer:
    return QuietServer(("127.0.0.1", port), Handler)


def main():
    port = int(os.environ.get("PORT", "8020"))
    server = make_server(port)
    print(f"Doc AI on http://127.0.0.1:{port} — document: {DOC.name} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
