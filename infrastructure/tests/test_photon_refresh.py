"""Tests for infrastructure/photon/photon-refresh.sh (Location Services
Release B.1, §21.11). The script runs for real under bash, against stand-in
curl, systemctl, df and flock commands and a local fake Photon; nothing
leaves the machine and no real service is touched."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "infrastructure" / "photon" / "photon-refresh.sh"
BASH = shutil.which("bash")

FIXTURE_POINTS = {
    "London": [-0.128, 51.507],
    "Eiffel Tower": [2.294, 48.858],
    "Sydney Opera House": [151.215, -33.857],
    "Edinburgh Castle": [-3.2, 55.949],
}


class FakePhoton(BaseHTTPRequestHandler):
    healthy = True
    # When set, only the initial release answers correctly: a newly switched
    # release returns wrong places, so the rollback can be checked exactly.
    new_release_broken = False
    # Written by the stand-in systemctl: "down", or the release now serving.
    serving_file: Path | None = None
    import_date = "2026-12-08"

    def log_message(self, *args: object) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        serving = "initial"
        if FakePhoton.serving_file is not None and FakePhoton.serving_file.exists():
            serving = FakePhoton.serving_file.read_text(encoding="utf-8").strip()
        if serving == "down":
            self.send_response(503)
            self.end_headers()
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/status":
            self._json({"status": "Ok", "import_date": FakePhoton.import_date})
            return
        query = urllib.parse.parse_qs(parsed.query).get("q", [""])[0]
        good = FakePhoton.healthy and not (FakePhoton.new_release_broken and serving != "initial")
        point = FIXTURE_POINTS.get(query) if good else [0, 0]
        features = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": point}}] if point else []
        self._json({"type": "FeatureCollection", "features": features})

    def _json(self, payload: object) -> None:
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


def make_archive(path: Path, members: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:bz2") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def unix(path: Path) -> str:
    """A path bash understands, on Windows (Git Bash) and elsewhere."""
    text = str(path).replace("\\", "/")
    if len(text) > 1 and text[1] == ":":
        text = f"/{text[0].lower()}{text[2:]}"
    return text


@unittest.skipIf(BASH is None, "bash is not available")
class PhotonRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakePhoton)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.photon_url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        FakePhoton.healthy = True
        FakePhoton.new_release_broken = False
        self.tmp = Path(tempfile.mkdtemp())
        self.base = self.tmp / "photon"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.archive = self.tmp / "dump.tar.bz2"
        make_archive(self.archive, {"photon_data/node_1/index": b"synthetic index"})
        self.calls = self.tmp / "calls.log"
        self.serving = self.tmp / "serving"
        FakePhoton.serving_file = self.serving
        self.fake_env: dict[str, str] = {}
        self.free_kb = 10**12
        self._write_fakes()
        self.base.mkdir()
        (self.base / "releases" / "initial" / "photon_data").mkdir(parents=True)
        os.symlink(self.base / "releases" / "initial", self.base / "current")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_fakes(self) -> None:
        python = unix(Path(sys.executable))
        fake_curl = self.bin / "fake_curl.py"
        fake_curl.write_text(
            "import hashlib, shutil, sys, os, urllib.request\n"
            "args = sys.argv[1:]\n"
            "url = [a for a in args if a.startswith('http')][-1]\n"
            "archive = os.environ['FAKE_ARCHIVE']\n"
            "if url.endswith('/status'):\n"
            "    try:\n"
            "        print(urllib.request.urlopen(url, timeout=5).read().decode())\n"
            "    except Exception:\n"
            "        sys.exit(7)\n"
            "elif '--head' in args:\n"
            "    print('HTTP/1.1 200 OK\\r')\n"
            "    print('Last-Modified: Mon, 08 Dec 2026 10:40:28 GMT\\r')\n"
            "    print('Content-Length: %d\\r' % os.path.getsize(archive))\n"
            "elif url.endswith('.md5'):\n"
            "    print(os.environ.get('FAKE_MD5') or hashlib.md5(open(archive,'rb').read()).hexdigest() + '  dump')\n"
            "else:\n"
            "    out = args[args.index('--output') + 1]\n"
            "    if os.environ.get('FAKE_DOWNLOAD_INTERRUPT'):\n"
            "        with open(archive, 'rb') as src, open(out, 'ab') as dst:\n"
            "            dst.write(src.read(64))\n"
            "        sys.stderr.write('curl: (18) transfer closed with outstanding read data remaining\\n')\n"
            "        sys.exit(18)\n"
            "    shutil.copy(archive, out)\n",
            encoding="utf-8",
        )
        scripts = {
            "curl": f'#!/usr/bin/env bash\nexec "{python}" "{unix(fake_curl)}" "$@"\n',
            # Stops and starts the fake Photon by writing which release it
            # serves. FAKE_NEW_RELEASE_WONT_START makes a new release fail to
            # start, as a broken index would.
            "systemctl": (
                "#!/usr/bin/env bash\n"
                f'echo "systemctl $*" >> "{unix(self.calls)}"\n'
                f'serving="{unix(self.serving)}"\n'
                'case "$1" in\n'
                '  stop) echo down > "$serving" ;;\n'
                '  start)\n'
                '    release="$(basename "$(readlink "$FAKE_CURRENT")")"\n'
                '    if [ "$release" != initial ] && [ -n "${FAKE_NEW_RELEASE_WONT_START:-}" ]; then\n'
                '      echo "Job for photon.service failed" >&2; exit 1\n'
                "    fi\n"
                '    echo "$release" > "$serving" ;;\n'
                "esac\n"
            ),
            "df": '#!/usr/bin/env bash\necho "Filesystem 1K-blocks Used Available"\necho "fake 1 1 ${FAKE_FREE_KB}"\n',
            "flock": '#!/usr/bin/env bash\n[ -n "${FAKE_LOCK_BUSY:-}" ] && exit 1\nexit 0\n',
            # Real tar, except that FAKE_EXTRACT_ENOSPC makes extraction run
            # out of space after writing part of the release.
            "tar": (
                "#!/usr/bin/env bash\n"
                'if [ -n "${FAKE_EXTRACT_ENOSPC:-}" ] && [[ " $* " == *" -xf "* ]]; then\n'
                '  dest=""; previous=""\n'
                '  for arg in "$@"; do [ "$previous" = "-C" ] && dest="$arg"; previous="$arg"; done\n'
                '  mkdir -p "$dest/photon_data" && echo partial > "$dest/photon_data/partial"\n'
                '  echo "tar: photon_data/node_1/index: Wrote only 0 of 10240 bytes: No space left on device" >&2\n'
                "  exit 2\n"
                "fi\n"
                f'exec "{unix(Path(shutil.which("tar") or "tar"))}" "$@"\n'
            ),
        }
        for name, body in scripts.items():
            path = self.bin / name
            path.write_text(body, encoding="utf-8", newline="\n")
            path.chmod(0o755)

    def run_refresh(self, **config: str) -> subprocess.CompletedProcess[str]:
        values = {
            "PHOTON_BASE_DIR": unix(self.base),
            "PHOTON_VERSION": "1.3.0",
            "DUMP_URL": "https://download.example.invalid/photon-db-planet-1.0-latest.tar.bz2",
            "PHOTON_URL": self.photon_url,
            "START_TIMEOUT": "5",
            "MARGIN_GB": "0",
            "CURL": unix(self.bin / "curl"),
            "SYSTEMCTL": unix(self.bin / "systemctl"),
            "DF": unix(self.bin / "df"),
            "TAR": unix(self.bin / "tar"),
            "PYTHON": unix(Path(sys.executable)),
            **config,
        }
        conf = self.tmp / "photon-refresh.conf"
        conf.write_text("".join(f"{k}='{v}'\n" for k, v in values.items()), encoding="utf-8", newline="\n")
        env = {
            **os.environ,
            "PHOTON_REFRESH_CONFIG": unix(conf),
            "FAKE_ARCHIVE": str(self.archive),
            "FAKE_FREE_KB": str(self.free_kb),
            "FAKE_CURRENT": unix(self.base / "current"),
            **self.fake_env,
            "PATH": f"{unix(self.bin)}{os.pathsep if os.name != 'nt' else ':'}{os.environ.get('PATH', '')}",
            # Git Bash on Windows: create real symlinks, as on the Ubuntu host.
            "MSYS": "winsymlinks:nativestrict",
        }
        return subprocess.run(
            [BASH, unix(SCRIPT)], env=env, capture_output=True, text=True, timeout=120, check=False
        )

    def history(self) -> list[dict[str, str]]:
        path = self.base / "state" / "history.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def current_release(self) -> str:
        return Path(os.readlink(self.base / "current")).name

    def test_switches_to_a_validated_new_release_and_keeps_the_previous(self) -> None:
        result = self.run_refresh()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotEqual(self.current_release(), "initial")
        self.assertTrue((self.base / "releases" / "initial" / "photon_data").exists())
        self.assertEqual(self.history()[-1]["outcome"], "switched")
        calls = self.calls.read_text(encoding="utf-8")
        self.assertIn("systemctl stop photon", calls)
        self.assertIn("systemctl start photon", calls)
        self.assertFalse(list((self.base / "staging").iterdir()))  # archive removed

    def test_a_second_run_with_the_same_dump_does_nothing(self) -> None:
        self.assertEqual(self.run_refresh().returncode, 0)
        switched_to = self.current_release()
        result = self.run_refresh()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.current_release(), switched_to)
        self.assertEqual(self.history()[-1]["outcome"], "up_to_date")

    def test_md5_mismatch_switches_nothing(self) -> None:
        os.environ["FAKE_MD5"] = "0" * 32
        try:
            result = self.run_refresh()
        finally:
            os.environ.pop("FAKE_MD5")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.current_release(), "initial")
        self.assertEqual(self.history()[-1]["step"], "integrity")
        self.assertFalse(self.calls.exists())

    def test_unsafe_archive_paths_are_refused(self) -> None:
        make_archive(self.archive, {"photon_data/ok": b"x", "../escape": b"y"})
        result = self.run_refresh()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.current_release(), "initial")
        self.assertEqual(self.history()[-1]["step"], "contents")
        self.assertEqual(sorted(p.name for p in (self.base / "releases").iterdir()), ["initial"])

    def test_entries_outside_photon_data_are_refused(self) -> None:
        make_archive(self.archive, {"photon_data/ok": b"x", "etc/cron.d/x": b"y"})
        self.assertEqual(self.run_refresh().returncode, 1)
        self.assertEqual(self.current_release(), "initial")

    def test_not_enough_disk_space_stops_before_downloading(self) -> None:
        self.free_kb = 1
        result = self.run_refresh(MARGIN_GB="1")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.history()[-1]["step"], "disk-space")
        self.assertFalse(list((self.base / "staging").iterdir()))

    def test_version_mismatch_is_refused(self) -> None:
        result = self.run_refresh(PHOTON_VERSION="0.7.4")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.history()[-1]["step"], "compatibility")

    def test_plain_http_upstream_is_refused(self) -> None:
        result = self.run_refresh(DUMP_URL="http://download.example.invalid/photon-db-planet-1.0-latest.tar.bz2")
        self.assertEqual(result.returncode, 2)

    def test_failed_validation_rolls_back_to_the_previous_release(self) -> None:
        FakePhoton.new_release_broken = True
        result = self.run_refresh()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.current_release(), "initial")
        entry = self.history()[-1]
        self.assertEqual(entry["outcome"], "rolled_back")
        self.assertEqual(entry["step"], "rollback")
        # Photon is serving the previous release again.
        self.assertEqual(self.serving.read_text(encoding="utf-8").strip(), "initial")
        # The new release is kept for inspection, never over the old one.
        self.assertEqual(len(list((self.base / "releases").iterdir())), 2)
        self.assertFalse((self.base / "state" / "applied").exists())

    def test_rollback_that_still_fails_is_reported_as_unhealthy(self) -> None:
        FakePhoton.healthy = False
        result = self.run_refresh()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.current_release(), "initial")
        self.assertEqual(self.history()[-1]["outcome"], "rolled_back_unhealthy")

    def test_a_new_release_that_will_not_start_is_rolled_back(self) -> None:
        self.fake_env["FAKE_NEW_RELEASE_WONT_START"] = "1"
        result = self.run_refresh()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.current_release(), "initial")
        self.assertEqual(self.history()[-1]["outcome"], "rolled_back")
        self.assertEqual(self.serving.read_text(encoding="utf-8").strip(), "initial")
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            calls,
            ["systemctl stop photon", "systemctl start photon", "systemctl stop photon", "systemctl start photon"],
        )

    def test_an_interrupted_download_switches_nothing_and_resumes_next_time(self) -> None:
        self.fake_env["FAKE_DOWNLOAD_INTERRUPT"] = "1"
        result = self.run_refresh()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.current_release(), "initial")
        self.assertEqual(self.history()[-1]["step"], "download")
        self.assertFalse(self.calls.exists())  # Photon never touched
        self.assertEqual(sorted(p.name for p in (self.base / "releases").iterdir()), ["initial"])
        partials = list((self.base / "staging").iterdir())
        self.assertEqual(len(partials), 1)
        self.assertTrue(partials[0].name.endswith(".tar.bz2.partial"))
        # The next run uses the same staging file, then switches normally.
        del self.fake_env["FAKE_DOWNLOAD_INTERRUPT"]
        result = self.run_refresh()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.history()[-1]["outcome"], "switched")
        self.assertFalse(list((self.base / "staging").iterdir()))

    def test_stale_staging_files_are_removed_before_downloading(self) -> None:
        staging = self.base / "staging"
        staging.mkdir()
        (staging / "dump-0123456789abcdef0123456789abcdef.tar.bz2.partial").write_bytes(b"old")
        (staging / "dump-20261201T033000Z.tar.bz2.partial").write_bytes(b"older layout")
        self.assertEqual(self.run_refresh().returncode, 0)
        self.assertFalse(list(staging.iterdir()))

    def test_a_corrupt_archive_with_a_matching_md5_is_refused(self) -> None:
        # Truncated bzip2 data: the published MD5 matches, but tar cannot read it.
        whole = self.archive.read_bytes()
        self.archive.write_bytes(whole[: len(whole) // 2])
        result = self.run_refresh()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.current_release(), "initial")
        self.assertEqual(self.history()[-1]["step"], "contents")
        self.assertFalse(self.calls.exists())
        self.assertFalse(list((self.base / "staging").iterdir()))
        self.assertEqual(sorted(p.name for p in (self.base / "releases").iterdir()), ["initial"])

    def test_running_out_of_space_while_extracting_switches_nothing(self) -> None:
        self.fake_env["FAKE_EXTRACT_ENOSPC"] = "1"
        result = self.run_refresh()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.current_release(), "initial")
        self.assertEqual(self.history()[-1]["step"], "extract")
        self.assertFalse(self.calls.exists())
        # The half-written release is removed; the working one is untouched.
        self.assertEqual(sorted(p.name for p in (self.base / "releases").iterdir()), ["initial"])

    def test_a_run_after_a_rollback_recovers_and_prunes_the_failed_release(self) -> None:
        FakePhoton.new_release_broken = True
        self.assertEqual(self.run_refresh().returncode, 1)
        self.assertEqual(len(list((self.base / "releases").iterdir())), 2)
        FakePhoton.new_release_broken = False
        time.sleep(1.1)  # release directories are named by the second
        result = self.run_refresh()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.history()[-1]["outcome"], "switched")
        names = sorted(p.name for p in (self.base / "releases").iterdir())
        # The new release and the one it replaced; the failed one is pruned.
        self.assertEqual(len(names), 2)
        self.assertIn("initial", names)
        self.assertEqual(self.current_release(), [n for n in names if n != "initial"][0])

    def test_overlapping_runs_are_refused(self) -> None:
        os.environ["FAKE_LOCK_BUSY"] = "1"
        try:
            result = self.run_refresh()
        finally:
            os.environ.pop("FAKE_LOCK_BUSY")
        self.assertEqual(result.returncode, 75)
        self.assertEqual(self.current_release(), "initial")

    def test_history_never_contains_search_text(self) -> None:
        self.run_refresh()
        text = (self.base / "state" / "history.jsonl").read_text(encoding="utf-8")
        for fixture in FIXTURE_POINTS:
            self.assertNotIn(fixture, text)


if __name__ == "__main__":
    unittest.main()
