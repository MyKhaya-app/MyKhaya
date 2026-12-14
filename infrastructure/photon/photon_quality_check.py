#!/usr/bin/env python3
"""Collect Photon search-quality evidence for MyKhaya (Location Services
Release B.1, Batch 0; docs/architecture/location-services.md §21.6).

Run by the Owner on a machine that can already reach the Photon server (for
example the Photon host itself, against http://127.0.0.1:2322). It never runs
against or inside MyKhaya, needs no credentials, and has no dependencies
beyond the Python 3.10+ standard library.

What it does:

* reads Photon's ``/status`` once and records it as returned (bounded);
* for every fixture in ``quality-fixtures.json`` (public places only), sends
  one search per parameter variant, sequentially, with a delay between
  requests, a timeout, no retries and no redirects;
* records each response's features, keeping only the geometry and the
  properties MyKhaya's adapter reads, so the output holds public geographic
  data only.

The output JSON is then analysed inside the MyKhaya API environment:
``python -m mykhaya.tools.photon_quality_report --input <file>``, which feeds
every recorded feature through MyKhaya's own normaliser.

Usage:
    python3 photon_quality_check.py --base-url http://127.0.0.1:2322 \\
        --output photon-quality.json

Never add a private address or a customer search to the fixtures.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FORMAT = "mykhaya-photon-quality"
FORMAT_VERSION = 1
MAX_RESPONSE_BYTES = 256 * 1024
MAX_STATUS_BYTES = 4 * 1024
DEFAULT_FIXTURES = Path(__file__).with_name("quality-fixtures.json")

# Properties MyKhaya's adapter (mykhaya.location.photon.normalise_feature)
# reads, plus the classification keys useful for diagnosis. Everything else
# Photon returns is dropped from the evidence file.
KEPT_PROPERTIES = (
    "name",
    "housenumber",
    "street",
    "locality",
    "district",
    "city",
    "county",
    "state",
    "country",
    "countrycode",
    "postcode",
    "type",
    "osm_key",
    "osm_value",
    "osm_type",
    "osm_id",
)

# Each variant is one request per fixture. "{country}" is replaced by the
# fixture's own country code.
VARIANTS: tuple[dict[str, Any], ...] = (
    {"name": "baseline_limit5", "params": {"limit": 5}},
    {"name": "limit15", "params": {"limit": 15}},
    {"name": "limit15_country", "params": {"limit": 15, "countrycode": "{country}"}},
    {"name": "limit15_lang_en", "params": {"limit": 15, "lang": "en"}},
    {
        "name": "limit15_country_lang_en",
        "params": {"limit": 15, "countrycode": "{country}", "lang": "en"},
    },
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: D102
        return None


def _opener() -> urllib.request.OpenerDirector:
    # No proxies from the environment, no redirects.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def validate_base_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("--base-url must be http:// or https:// with a host")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
        raise ValueError("--base-url must be scheme://host[:port] only (no path, query or user)")
    return f"{parsed.scheme}://{parsed.netloc}"


def load_fixtures(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    fixtures = data.get("fixtures") if isinstance(data, dict) else None
    if not isinstance(fixtures, list) or not fixtures:
        raise ValueError("fixtures file has no fixtures")
    seen: set[str] = set()
    for fixture in fixtures:
        if not isinstance(fixture, dict):
            raise ValueError("each fixture must be an object")
        fixture_id = fixture.get("id")
        query = fixture.get("query")
        country = fixture.get("country")
        if not isinstance(fixture_id, str) or not fixture_id or fixture_id in seen:
            raise ValueError(f"fixture id missing or repeated: {fixture_id!r}")
        if not isinstance(query, str) or not 1 <= len(query) <= 200:
            raise ValueError(f"fixture {fixture_id}: query must be 1-200 characters")
        if not (isinstance(country, str) and len(country) == 2 and country.isalpha()):
            raise ValueError(f"fixture {fixture_id}: country must be a two-letter code")
        seen.add(fixture_id)
    return fixtures


def _read_bounded(response: Any, limit: int) -> bytes | None:
    body = response.read(limit + 1)
    return None if len(body) > limit else body


def _trim_feature(feature: Any) -> dict[str, Any] | None:
    if not isinstance(feature, dict):
        return None
    properties = feature.get("properties")
    geometry = feature.get("geometry")
    if not isinstance(properties, dict):
        properties = {}
    return {
        "type": feature.get("type"),
        "geometry": geometry if isinstance(geometry, dict) else None,
        "properties": {key: properties[key] for key in KEPT_PROPERTIES if key in properties},
    }


def fetch_status(opener: urllib.request.OpenerDirector, base_url: str, timeout: float) -> dict:
    try:
        with opener.open(f"{base_url}/status", timeout=timeout) as response:
            body = _read_bounded(response, MAX_STATUS_BYTES)
            if body is None:
                return {"error": "oversized"}
            try:
                return {"http_status": response.status, "json": json.loads(body)}
            except ValueError:
                return {"http_status": response.status, "error": "not_json"}
    except urllib.error.HTTPError as exc:
        exc.close()
        return {"http_status": exc.code, "error": "http_status"}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"error": "connectivity"}


def search(
    opener: urllib.request.OpenerDirector,
    base_url: str,
    query: str,
    params: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    url = f"{base_url}/api?" + urllib.parse.urlencode({"q": query, **params})
    started = time.monotonic()
    outcome: dict[str, Any] = {}
    try:
        with opener.open(url, timeout=timeout) as response:
            body = _read_bounded(response, MAX_RESPONSE_BYTES)
            outcome["http_status"] = response.status
            if body is None:
                outcome["error"] = "oversized"
            else:
                try:
                    payload = json.loads(body)
                except ValueError:
                    payload = None
                features = payload.get("features") if isinstance(payload, dict) else None
                if not isinstance(features, list):
                    outcome["error"] = "malformed"
                else:
                    outcome["features"] = [
                        trimmed for trimmed in map(_trim_feature, features) if trimmed
                    ]
    except urllib.error.HTTPError as exc:
        exc.close()
        outcome = {"http_status": exc.code, "error": "http_status"}
    except (urllib.error.URLError, TimeoutError, OSError):
        outcome = {"error": "connectivity"}
    outcome["latency_ms"] = int((time.monotonic() - started) * 1000)
    return outcome


def collect(
    base_url: str,
    fixtures: list[dict[str, Any]],
    *,
    timeout: float = 5.0,
    delay: float = 0.2,
    opener: urllib.request.OpenerDirector | None = None,
    sleep: Any = time.sleep,
) -> dict[str, Any]:
    opener = opener or _opener()
    results: list[dict[str, Any]] = []
    for fixture in fixtures:
        for variant in VARIANTS:
            country = fixture["country"].upper()
            params = {
                key: value.replace("{country}", country) if isinstance(value, str) else value
                for key, value in variant["params"].items()
            }
            outcome = search(opener, base_url, fixture["query"], params, timeout)
            results.append(
                {
                    "fixture_id": fixture["id"],
                    "variant": variant["name"],
                    "params": params,
                    **outcome,
                }
            )
            sleep(delay)
    return {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "variants": [variant["name"] for variant in VARIANTS],
        "status": fetch_status(opener, base_url, timeout),
        "fixtures": fixtures,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:2322")
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--delay", type=float, default=0.2, help="seconds between requests")
    args = parser.parse_args(argv)
    try:
        base_url = validate_base_url(args.base_url)
        fixtures = load_fixtures(args.fixtures)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not 0.5 <= args.timeout <= 30 or not 0 <= args.delay <= 10:
        print("error: --timeout must be 0.5-30 and --delay 0-10 seconds", file=sys.stderr)
        return 2
    evidence = collect(base_url, fixtures, timeout=args.timeout, delay=args.delay)
    args.output.write_text(json.dumps(evidence, indent=1, ensure_ascii=False), encoding="utf-8")
    failed = sum(1 for result in evidence["results"] if result.get("error"))
    print(
        f"Wrote {args.output}: {len(evidence['results'])} searches "
        f"({failed} failed), status: {evidence['status'].get('error') or 'ok'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
