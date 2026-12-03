"""Tests for the telemetry source resolver."""

from __future__ import annotations

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from asteria_sources import (
    RemoteFile,
    SourceError,
    fetch_bytes,
    list_remote_telemetry,
    load_remote_telemetry,
    parse_github_url,
)

ROOT = Path(__file__).resolve().parents[1]

CSV = (
    b"event_id,timestamp,actor,tool,resource,action,outcome,scope,owner\n"
    b"EVT-1,2026-01-01T00:00:00+00:00,agent-a,tool-x,res-1,read,allowed,read,team-a\n"
    b"EVT-2,2026-01-01T00:05:00+00:00,agent-a,tool-x,res-2,write,denied,write,team-a\n"
)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self.send_response(200)
        self.send_header("Content-Type", "text/csv")
        self.send_header("Content-Length", str(len(CSV)))
        self.end_headers()
        self.wfile.write(CSV)

    def log_message(self, *args) -> None:  # silence the test server
        pass


class ParseTests(unittest.TestCase):
    def test_blob_url(self) -> None:
        self.assertEqual(
            parse_github_url("https://github.com/acme/telemetry/blob/main/data/flows.csv"),
            ("acme", "telemetry", "main", "data/flows.csv"),
        )

    def test_raw_host_and_tree(self) -> None:
        self.assertEqual(
            parse_github_url("https://raw.githubusercontent.com/acme/telemetry/main/a.jsonl"),
            ("acme", "telemetry", "main", "a.jsonl"),
        )
        self.assertEqual(
            parse_github_url("https://github.com/acme/telemetry/tree/dev/logs"),
            ("acme", "telemetry", "dev", "logs"),
        )

    def test_repository_root(self) -> None:
        self.assertEqual(
            parse_github_url("https://github.com/acme/telemetry"),
            ("acme", "telemetry", None, ""),
        )

    def test_non_github(self) -> None:
        self.assertIsNone(parse_github_url("https://example.com/telemetry.csv"))


class RemoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_direct_github_file_needs_no_api(self) -> None:
        files = list_remote_telemetry(
            "https://github.com/acme/telemetry/blob/main/data/flows.csv"
        )
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].name, "flows.csv")
        self.assertIn("raw.githubusercontent.com/acme/telemetry/main/data/flows.csv", files[0].url)

    def test_generic_url(self) -> None:
        url = f"http://127.0.0.1:{self.port}/telemetry.csv"
        files = list_remote_telemetry(url)
        self.assertEqual(files[0].name, "telemetry.csv")
        self.assertEqual(files[0].url, url)

    def test_unsupported_extension(self) -> None:
        with self.assertRaises(SourceError):
            list_remote_telemetry(f"http://127.0.0.1:{self.port}/notes.txt")

    def test_fetch_and_load(self) -> None:
        file = RemoteFile("telemetry.csv", f"http://127.0.0.1:{self.port}/telemetry.csv")
        bundle = load_remote_telemetry(file, repository_root=ROOT)
        self.assertEqual(len(bundle.events), 2)
        self.assertEqual(bundle.source_name, "telemetry.csv")

    def test_size_limit(self) -> None:
        with self.assertRaises(SourceError):
            fetch_bytes(f"http://127.0.0.1:{self.port}/telemetry.csv", max_bytes=10)


if __name__ == "__main__":
    unittest.main()
