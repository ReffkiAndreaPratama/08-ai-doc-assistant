"""Tests for Doc AI: PDF extraction, chunking, TF-IDF retrieval, QA, server.

Run: python -m unittest discover -s tests -v
"""

import http.client
import json
import subprocess
import sys
import threading
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import doc_ai  # noqa: E402
import server as srv  # noqa: E402


def make_pdf(lines, compress=False):
    """Build a minimal valid PDF with the given text lines on one page."""
    content = "BT /F1 12 Tf 72 720 Td 14 TL "
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content += f"({safe}) Tj T* "
    content += "ET"
    stream = content.encode("latin-1")
    filter_decl = ""
    if compress:
        stream = zlib.compress(stream)
        filter_decl = " /Filter /FlateDecode"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + filter_decl.encode() +
        b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


TEXT = (
    "The Apollo programme reached the Moon in 1969. "
    "The marketing budget for Apollo was 400 million dollars per year. "
    "Cooking pasta requires boiling salted water. "
    "Engineers tested the lunar module over vacuum chambers for months. "
    "The lunar module landed crews safely on the lunar surface. "
    "Banana bread recipes usually need ripe bananas and flour."
)


class PdfExtractionTests(unittest.TestCase):
    def test_uncompressed_pdf(self):
        data = make_pdf(["The budget is 180000 euros", "Marketing funds the launch"])
        text = doc_ai.extract_pdf_text(data)
        self.assertIn("budget is 180000 euros", text)
        self.assertIn("Marketing funds", text)

    def test_flate_decode_pdf(self):
        data = make_pdf(["Compressed stream text survives"], compress=True)
        text = doc_ai.extract_pdf_text(data)
        self.assertIn("Compressed stream text survives", text)

    def test_escaped_parens(self):
        data = make_pdf(["Costs (net) rose 5%"])
        text = doc_ai.extract_pdf_text(data)
        self.assertIn("Costs (net) rose 5%", text)

    def test_garbage_yields_empty(self):
        self.assertEqual(doc_ai.extract_pdf_text(b"not a pdf at all"), "")


class PipelineTests(unittest.TestCase):
    def test_chunking_splits_and_overlaps(self):
        long_text = " ".join(f"Sentence number {i} about topic {i}." for i in range(60))
        chunks = doc_ai.chunk_text(long_text, max_chars=200, overlap_sentences=1)
        self.assertGreater(len(chunks), 2)
        flat = " ".join(chunks)
        self.assertIn("Sentence number 0", flat)
        self.assertIn("Sentence number 59", flat)

    def test_tfidf_ranks_relevant_chunk_first(self):
        doc = doc_ai.Document(TEXT)
        hits = doc.index.search("marketing budget Apollo", top_k=3)
        self.assertTrue(hits)
        top_chunk = doc.chunks[hits[0][0]]
        self.assertIn("marketing budget", top_chunk.lower())

    def test_ask_answers_with_grounding(self):
        doc = doc_ai.Document(TEXT)
        result = doc.ask("What was the marketing budget for Apollo?")
        self.assertTrue(result["grounded"])
        self.assertIn("400 million", result["answer"])

    def test_ask_unknown_topic_is_honest(self):
        doc = doc_ai.Document(TEXT)
        result = doc.ask("What is the weather forecast for Mars tomorrow?")
        self.assertFalse(result["grounded"])

    def test_summarize_picks_representative_sentences_in_order(self):
        doc = doc_ai.Document(TEXT)
        summary = doc.summarize(3)
        self.assertEqual(len(summary), 3)
        positions = [doc.sentences.index(s) for s in summary]
        self.assertEqual(positions, sorted(positions))

    def test_sample_document_end_to_end(self):
        doc = doc_ai.Document.from_path(ROOT / "samples" / "quarterly_brief.txt")
        self.assertGreater(len(doc.sentences), 15)
        result = doc.ask("What is the marketing budget?")
        self.assertIn("180000", result["answer"])
        summary = doc.summarize(5)
        self.assertEqual(len(summary), 5)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_doc = srv.DOC
        srv.DOC = doc_ai.Document(TEXT, "apollo.txt")
        cls.httpd = srv.make_server(0)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        srv.DOC = cls.old_doc

    def call(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        payload = json.dumps(body) if body is not None else None
        conn.request(method, path, payload, {"Content-Type": "application/json"} if payload else {})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, (json.loads(raw) if raw else None)

    def test_meta_and_summary(self):
        status, meta = self.call("GET", "/api/meta")
        self.assertEqual(status, 200)
        self.assertEqual(meta["name"], "apollo.txt")
        status, summary = self.call("GET", "/api/summary?n=2")
        self.assertEqual(len(summary["sentences"]), 2)

    def test_ask_endpoint(self):
        status, data = self.call("POST", "/api/ask", {"question": "marketing budget Apollo?"})
        self.assertEqual(status, 200)
        self.assertIn("400 million", data["answer"])
        status, _ = self.call("POST", "/api/ask", {"question": "  "})
        self.assertEqual(status, 400)


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "doc_ai.py"), *args],
            capture_output=True, text=True, timeout=60,
        )

    def test_cli_ask_and_summarize(self):
        sample = str(ROOT / "samples" / "quarterly_brief.txt")
        result = self.run_cli("ask", sample, "What is the marketing budget?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("180000", result.stdout)

        result = self.run_cli("summarize", sample, "--sentences", "3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.strip().splitlines()), 3)


if __name__ == "__main__":
    unittest.main()
