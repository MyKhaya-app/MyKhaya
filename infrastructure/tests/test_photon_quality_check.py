"""Tests for infrastructure/photon/photon_quality_check.py (Location Services
Release B.1, Batch 0). A local fake Photon server stands in for the real one;
nothing leaves the machine."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "infrastructure" / "photon" / "photon_quality_check.py"
FIXTURES = ROOT / "infrastructure" / "photon" / "quality-fixtures.json"

spec = importlib.util.spec_from_file_location("photon_quality_check", SCRIPT)
assert spec and spec.loader
check = importlib.util.module_from_spec(spec)
sys.modules["photon_quality_check"] = check
spec.loader.exec_module(check)


class FakePhoton(BaseHTTPRequestHandler):
    requests: list[str] = []
    mode = "ok"

    def log_message(self, *args: object) -> None:  # silence
        pass

    def do_GET(self) -> None:  # noqa: N802
        FakePhoton.requests.append(self.path)
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/status":
            self._json({"status": "Ok", "import_date": "2026-12-08T00:00:00Z"})
            return
        if FakePhoton.mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/")
            self.end_headers()
            return
        if FakePhoton.mode == "error":
            self.send_response(500)
            self.end_headers()
            return
        if FakePhoton.mode == "oversized":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"x" * (check.MAX_RESPONSE_BYTES + 10))
            return
        feature = {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-0.1419, 51.5014]},
            "properties": {
                "name": "Buckingham Palace",
                "city": "London",
                "country": "United Kingdom",
                "osm_key": "tourism",
                "osm_id": 1,
                "osm_type": "W",
                "extent": [1, 2, 3, 4],
                "unexpected": "dropped",
            },
        }
        self._json({"type": "FeatureCollection", "features": [feature]})

    def _json(self, payload: object) -> None:
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


class PhotonQualityCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakePhoton)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        FakePhoton.requests = []
        FakePhoton.mode = "ok"

    def fixtures(self) -> list[dict]:
        return [
            {"id": "a", "category": "x", "query": "SW1A 1AA", "country": "gb", "expected": []},
            {"id": "b", "category": "x", "query": "Paris", "country": "FR", "expected": []},
        ]

    def test_shipped_fixtures_are_valid(self) -> None:
        fixtures = check.load_fixtures(FIXTURES)
        self.assertGreaterEqual(len(fixtures), 30)
        categories = {fixture["category"] for fixture in fixtures}
        for required in (
            "postcode_full",
            "postcode_partial",
            "street",
            "school",
            "hospital",
            "shop_restaurant",
            "leisure",
            "town_village",
            "duplicate_name",
            "international",
        ):
            self.assertIn(required, categories)
        for fixture in fixtures:
            for expected in fixture["expected"]:
                self.assertTrue(-90 <= expected["lat"] <= 90 and -180 <= expected["lon"] <= 180)
                self.assertGreater(expected["tolerance_km"], 0)

    def test_base_url_validation(self) -> None:
        self.assertEqual(check.validate_base_url("http://127.0.0.1:2322/"), "http://127.0.0.1:2322")
        for bad in (
            "ftp://127.0.0.1",
            "http://127.0.0.1:2322/api",
            "http://127.0.0.1:2322/?q=x",
            "http://user@127.0.0.1",
            "127.0.0.1:2322",
        ):
            with self.assertRaises(ValueError):
                check.validate_base_url(bad)

    def test_fixture_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f.json"
            for broken in (
                {"fixtures": []},
                {"fixtures": [{"id": "a", "query": "", "country": "GB"}]},
                {"fixtures": [{"id": "a", "query": "x", "country": "GBR"}]},
                {"fixtures": [{"id": "a", "query": "x", "country": "GB"}, {"id": "a", "query": "y", "country": "GB"}]},
            ):
                path.write_text(json.dumps(broken), encoding="utf-8")
                with self.assertRaises(ValueError):
                    check.load_fixtures(path)

    def test_collects_every_variant_and_status_with_trimmed_properties(self) -> None:
        evidence = check.collect(self.base_url, self.fixtures(), delay=0, sleep=lambda _s: None)
        self.assertEqual(evidence["format"], check.FORMAT)
        self.assertEqual(evidence["status"]["json"]["import_date"], "2026-12-08T00:00:00Z")
        self.assertEqual(len(evidence["results"]), 2 * len(check.VARIANTS))
        first = evidence["results"][0]
        props = first["features"][0]["properties"]
        self.assertEqual(props["name"], "Buckingham Palace")
        self.assertNotIn("extent", props)
        self.assertNotIn("unexpected", props)
        # One request per fixture per variant plus one /status; nothing else.
        searches = [path for path in FakePhoton.requests if path.startswith("/api?")]
        self.assertEqual(len(searches), 2 * len(check.VARIANTS))
        self.assertEqual(FakePhoton.requests.count("/status"), 1)
        sent = [urllib.parse.parse_qs(urllib.parse.urlsplit(p).query) for p in searches]
        self.assertTrue(all(set(q) <= {"q", "limit", "countrycode", "lang"} for q in sent))
        # The fixture's own country is uppercased into countrycode.
        self.assertIn(["GB"], [q.get("countrycode") for q in sent])
        self.assertIn(["FR"], [q.get("countrycode") for q in sent])

    def test_failures_are_recorded_not_retried(self) -> None:
        for mode, expected in (("error", "http_status"), ("redirect", "http_status"), ("oversized", "oversized")):
            FakePhoton.requests = []
            FakePhoton.mode = mode
            evidence = check.collect(self.base_url, self.fixtures()[:1], delay=0, sleep=lambda _s: None)
            self.assertTrue(all(r["error"] == expected for r in evidence["results"]), mode)
            searches = [p for p in FakePhoton.requests if p.startswith("/api?")]
            self.assertEqual(len(searches), len(check.VARIANTS), mode)

    def test_unreachable_server_is_connectivity_error(self) -> None:
        evidence = check.collect("http://127.0.0.1:9", self.fixtures()[:1], timeout=0.5, delay=0, sleep=lambda _s: None)
        self.assertEqual(evidence["status"]["error"], "connectivity")
        self.assertTrue(all(r["error"] == "connectivity" for r in evidence["results"]))

    def test_main_writes_output_and_rejects_bad_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "out.json"
            fixtures = Path(tmp) / "fixtures.json"
            fixtures.write_text(json.dumps({"fixtures": self.fixtures()[:1]}), encoding="utf-8")
            code = check.main(
                ["--base-url", self.base_url, "--fixtures", str(fixtures), "--output", str(output), "--delay", "0"]
            )
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["format"], check.FORMAT)
            self.assertEqual(check.main(["--base-url", "http://x/api", "--output", str(output)]), 2)
            self.assertEqual(
                check.main(["--base-url", self.base_url, "--output", str(output), "--timeout", "100"]), 2
            )


if __name__ == "__main__":
    unittest.main()
