"""Private Photon adapter (Photon 1.3 search API).

One bounded GET to the fixed ``/api`` path of the deployment-configured
private endpoint (``location.config.photon_base_url``). Redirects are never
followed, proxy environment variables are ignored (``trust_env=False`` on the
clients that call this), the response body is capped, and the GeoJSON is
parsed strictly into normalised results. Untrusted provider fields are
reduced to bounded plain text; URLs, HTML, extents and anything else are
ignored.

The query is personal data. It is never logged, never put into an exception
message, metric or alert, and failures are reported as coarse categories only.
httpx logs request URLs (which contain the query) at INFO; that logger is
pinned to WARNING here so a future logging change cannot start emitting them.
"""

from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass
from typing import Any, Literal

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

MAX_RESPONSE_BYTES = 128 * 1024
API_PATH = "/api"
# Result language (D-18): the app's language. MyKhaya has no per-person
# language preference yet, so English; Photon falls back to the local name
# where no English name exists.
RESULT_LANGUAGE = "en"

FailureCategory = Literal["timeout", "connectivity", "http_status", "malformed", "oversized"]

# OSM keys whose features are specific places (a venue, shop, school...).
_PLACE_KEYS = {
    "amenity",
    "shop",
    "leisure",
    "tourism",
    "building",
    "office",
    "craft",
    "healthcare",
    "historic",
    "sport",
    "club",
    "aeroway",
    "railway",
    "public_transport",
}
_APPROXIMATE_TYPES = {"street", "locality", "district", "city", "county", "state", "country"}


@dataclass(frozen=True)
class PhotonResult:
    name: str
    address: str | None
    country: str | None
    lat: float
    lon: float
    precision: Literal["exact", "approximate", "unknown"]
    ref: str | None


@dataclass(frozen=True)
class PhotonOutcome:
    results: list[PhotonResult]
    failure: FailureCategory | None
    latency_ms: int

    @property
    def ok(self) -> bool:
        return self.failure is None


def _text(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())
    return cleaned[:limit] or None


def _precision(props: dict[str, Any]) -> Literal["exact", "approximate", "unknown"]:
    kind = props.get("type")
    if kind == "house" or props.get("housenumber"):
        return "exact"
    if props.get("osm_key") in _PLACE_KEYS:
        return "exact"
    if kind in _APPROXIMATE_TYPES:
        return "approximate"
    return "unknown"


def normalise_feature(feature: Any) -> PhotonResult | None:
    if not isinstance(feature, dict):
        return None
    geometry = feature.get("geometry")
    props = feature.get("properties")
    if not isinstance(geometry, dict) or not isinstance(props, dict):
        return None
    coordinates = geometry.get("coordinates")
    if geometry.get("type") != "Point" or not isinstance(coordinates, list) or len(coordinates) < 2:
        return None
    lon, lat = coordinates[0], coordinates[1]
    if isinstance(lon, bool) or isinstance(lat, bool):
        return None
    if not isinstance(lon, (int, float)) or not isinstance(lat, (int, float)):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None

    street = _text(props.get("street"), 120)
    housenumber = _text(props.get("housenumber"), 20)
    street_line = " ".join(part for part in (housenumber, street) if part) or None
    # Fall back through progressively broader parts, so a result identified
    # only by a postcode or locality is shown instead of silently dropped
    # (finding F-3, §21.6).
    name = (
        _text(props.get("name"), 200)
        or street_line
        or _text(props.get("city"), 120)
        or _text(props.get("postcode"), 20)
        or _text(props.get("locality"), 120)
        or _text(props.get("district"), 120)
        or _text(props.get("county"), 120)
        or _text(props.get("state"), 120)
    )
    if not name:
        return None
    parts: list[str] = []
    for value in (
        street_line,
        _text(props.get("locality"), 120) or _text(props.get("district"), 120),
        _text(props.get("city"), 120),
        _text(props.get("postcode"), 20),
        _text(props.get("state"), 120),
        _text(props.get("country"), 120),
    ):
        if value and value != name and value not in parts:
            parts.append(value)
    address = ", ".join(parts)[:512] or None
    osm_type = _text(props.get("osm_type"), 1)
    osm_id = props.get("osm_id")
    ref = (
        f"{osm_type}{osm_id}"[:64]
        if osm_type and isinstance(osm_id, int) and not isinstance(osm_id, bool)
        else None
    )
    return PhotonResult(
        name=name,
        address=address,
        country=_text(props.get("country"), 120),
        lat=float(lat),
        lon=float(lon),
        precision=_precision(props),
        ref=ref,
    )


async def search(
    client: httpx.AsyncClient,
    base_url: str,
    query: str,
    *,
    limit: int,
    timeout_seconds: float,
    country_code: str | None = None,
    lang: str | None = None,
) -> PhotonOutcome:
    """Search Photon once. Never raises for provider failures; never retries.

    ``country_code`` (an ISO 3166-1 alpha-2 code already validated against
    mykhaya.countries) restricts results to that country with Photon's
    ``countrycode`` filter (Photon 1.1+); None searches worldwide."""
    params = {"q": query, "limit": str(limit)}
    if lang:
        params["lang"] = lang
    if country_code:
        params["countrycode"] = country_code
    started = time.monotonic()

    def done(results: list[PhotonResult], failure: FailureCategory | None) -> PhotonOutcome:
        return PhotonOutcome(results, failure, int((time.monotonic() - started) * 1000))

    try:
        async with client.stream(
            "GET",
            f"{base_url}{API_PATH}",
            params=params,
            timeout=timeout_seconds,
            follow_redirects=False,
        ) as response:
            if response.status_code != 200:
                return done([], "http_status")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    return done([], "oversized")
    except httpx.TimeoutException:
        return done([], "timeout")
    except httpx.HTTPError:
        return done([], "connectivity")

    try:
        payload = json.loads(bytes(body))
    except ValueError:
        return done([], "malformed")
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        return done([], "malformed")
    features = payload.get("features")
    if not isinstance(features, list):
        return done([], "malformed")
    results: list[PhotonResult] = []
    for feature in features:
        result = normalise_feature(feature)
        if result is not None:
            results.append(result)
        if len(results) >= limit:
            break
    return done(results, None)
