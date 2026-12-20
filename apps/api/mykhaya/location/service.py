"""Location search orchestration (Photon only in Release B).

The router authenticates the person, checks current Home membership, the
Calendar write capability and the feature flag before calling ``search``.
This module then applies, in order:

1. the PCC switch and deployment configuration (Photon off or unconfigured:
   nothing is sent);
2. per-person, per-Home and global Photon rate limits (Redis; any Redis
   failure fails closed, like every other limiter here);
3. the per-process circuit breaker (three qualifying failures in a rolling
   minute open it for 60 seconds; one trial request then decides);
4. one bounded Photon request — never retried;
5. server-held selection references: each result is stored in Redis for a
   short TTL, bound to the person and Home, and only that reference is
   returned. Saving an event resolves the reference server-side, so
   client-supplied coordinates are never trusted.

Aggregate counters (no query text, no Home or person identifiers) feed the
PCC usage panel. The query itself is never stored, logged or counted.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import time
from collections import deque
from collections.abc import Awaitable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

import httpx
import structlog
from fastapi import HTTPException, Request
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.config import Settings
from mykhaya.location import config as location_config
from mykhaya.location import photon
from mykhaya.location.snapshot import ATTRIBUTION_SOURCES, LocationSnapshot, parse_snapshot
from mykhaya.rate_limit import enforce_rate_limit

log = structlog.get_logger()

SearchState = Literal["ok", "no_results", "unavailable", "rate_limited"]

SELECTION_PREFIX = "location:selection:"
STATS_PREFIX = "location:stats:"
CIRCUIT_PREFIX = "location:circuit:photon:"
STATS_RETENTION_DAYS = 8
LATENCY_BUCKETS = ((200, "lt_200ms"), (500, "lt_500ms"), (1000, "lt_1000ms"))

# Circuit breaker (per process, keyed per provider; v1.3 §10 defaults).
CIRCUIT_FAILURES = 3
CIRCUIT_WINDOW_SECONDS = 60.0
CIRCUIT_OPEN_SECONDS = 60.0


def _redis(settings: Settings) -> Redis:
    return cast(Redis, Redis.from_url(settings.redis_url, socket_timeout=2, decode_responses=True))


# --- Circuit breaker -----------------------------------------------------------


@dataclass
class CircuitBreaker:
    failures: deque[float] = field(default_factory=deque)
    open_until: float = 0.0
    trial_in_flight: bool = False

    def state(self, now: float | None = None) -> Literal["closed", "open", "half_open"]:
        now = time.monotonic() if now is None else now
        if self.open_until and now < self.open_until:
            return "open"
        if self.open_until:
            return "half_open"
        return "closed"

    def allow(self, now: float | None = None) -> bool:
        state = self.state(now)
        if state == "open":
            return False
        if state == "half_open":
            if self.trial_in_flight:
                return False
            self.trial_in_flight = True
        return True

    def record(self, success: bool, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self.trial_in_flight = False
        if success:
            self.failures.clear()
            self.open_until = 0.0
            return
        if self.state(now) == "half_open":
            self.open_until = now + CIRCUIT_OPEN_SECONDS
            return
        self.failures.append(now)
        while self.failures and now - self.failures[0] > CIRCUIT_WINDOW_SECONDS:
            self.failures.popleft()
        if len(self.failures) >= CIRCUIT_FAILURES:
            self.failures.clear()
            self.open_until = now + CIRCUIT_OPEN_SECONDS


_photon_circuit = CircuitBreaker()
_photon_circuit_endpoint: str | None = None
_PROCESS_ID = f"{socket.gethostname()}-{os.getpid()}"[:80]


def photon_circuit() -> CircuitBreaker:
    return _photon_circuit


async def _publish_circuit(settings: Settings) -> None:
    """Best effort: lets PCC show each API process's breaker (absent = unknown)."""
    redis = _redis(settings)
    try:
        await redis.set(f"{CIRCUIT_PREFIX}{_PROCESS_ID}", _photon_circuit.state(), ex=300)
    except RedisError:
        pass
    finally:
        await redis.aclose()


# --- HTTP client ---------------------------------------------------------------

_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=5),
        )
    return _client


async def close_http_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


# --- Usage statistics (aggregate only) -----------------------------------------


async def _count(settings: Settings, fields: dict[str, int]) -> None:
    key = f"{STATS_PREFIX}{datetime.now(UTC).date().isoformat()}"
    redis = _redis(settings)
    try:
        pipe = redis.pipeline()
        for name, amount in fields.items():
            pipe.hincrby(key, name, amount)
        pipe.expire(key, int(timedelta(days=STATS_RETENTION_DAYS).total_seconds()))
        await pipe.execute()
    except RedisError:
        pass
    finally:
        await redis.aclose()


def _latency_bucket(latency_ms: int) -> str:
    for limit, name in LATENCY_BUCKETS:
        if latency_ms < limit:
            return name
    return "gte_1000ms"


async def record_selection_saved(settings: Settings) -> None:
    await _count(settings, {"selections_saved": 1})


async def usage(settings: Settings, days: int = 7) -> list[dict[str, Any]]:
    """Daily aggregate counters for PCC, newest first. Unknown on Redis error."""
    today = datetime.now(UTC).date()
    redis = _redis(settings)
    try:
        rows = []
        for offset in range(days):
            day = today - timedelta(days=offset)
            values = await cast(
                Awaitable[dict[str, str]], redis.hgetall(f"{STATS_PREFIX}{day.isoformat()}")
            )
            rows.append({"date": day.isoformat(), **{k: int(v) for k, v in values.items()}})
        return rows
    except RedisError:
        return []
    finally:
        await redis.aclose()


async def circuit_states(settings: Settings) -> list[dict[str, str]]:
    redis = _redis(settings)
    try:
        states = []
        async for key in redis.scan_iter(match=f"{CIRCUIT_PREFIX}*", count=100):
            value = await redis.get(key)
            if value:
                states.append({"process": key[len(CIRCUIT_PREFIX) :], "state": value})
        return sorted(states, key=lambda item: item["process"])
    except RedisError:
        return []
    finally:
        await redis.aclose()


# --- Selection references --------------------------------------------------------


async def _store_selections(
    settings: Settings,
    actor_id: str,
    home_id: str,
    results: list[photon.PhotonResult],
) -> list[str]:
    now = datetime.now(UTC)
    references = []
    redis = _redis(settings)
    try:
        pipe = redis.pipeline()
        for result in results:
            reference = secrets.token_urlsafe(18)
            snapshot = LocationSnapshot(
                provider="photon",
                name=result.name,
                address=result.address,
                lat=result.lat,
                lon=result.lon,
                precision=result.precision,
                ref=result.ref,
                attribution=("osm",),
                selected_at=now,
            )
            payload = {"actor": actor_id, "home": home_id, "snapshot": snapshot.stored()}
            pipe.set(
                f"{SELECTION_PREFIX}{reference}",
                json.dumps(payload),
                ex=settings.location_selection_ttl_seconds,
            )
            references.append(reference)
        await pipe.execute()
    finally:
        await redis.aclose()
    return references


async def reuse_selection(
    settings: Settings,
    actor_id: str,
    home_id: str,
    stored: dict[str, Any] | None,
    source: dict[str, str | None] | None = None,
) -> str | None:
    """A selection reference for a place already saved on an event the caller
    may view (previous-event reuse, LOC-009). The place is re-read from the
    database, never from the client, and the reference is bound to the same
    person and Home with the usual lifetime, so saving it goes through the
    exact path a search selection does. None when there is no valid place or
    references cannot be stored right now (reuse then carries the label only)."""
    snapshot = parse_snapshot(stored)
    if snapshot is None:
        return None
    reference = secrets.token_urlsafe(18)
    payload: dict[str, Any] = {"actor": actor_id, "home": home_id, "snapshot": snapshot.stored()}
    if source is not None:
        # The stored event the place came from: saving rechecks that the
        # person can still see it (§21.17).
        payload["source"] = source
    redis = _redis(settings)
    try:
        await redis.set(
            f"{SELECTION_PREFIX}{reference}",
            json.dumps(payload),
            ex=settings.location_selection_ttl_seconds,
        )
    except RedisError:
        return None
    finally:
        await redis.aclose()
    return reference


class SelectionUnavailableError(Exception):
    """Selections cannot be resolved right now (Redis unavailable)."""


@dataclass(frozen=True)
class ResolvedSelection:
    snapshot: LocationSnapshot
    # Set when the place was reused from a stored event: {"event_id", "exception_id"}.
    source: dict[str, str | None] | None


async def resolve_selection(
    settings: Settings, reference: str | None, *, actor_id: str, home_id: str
) -> LocationSnapshot | None:
    resolved = await resolve_selection_with_source(
        settings, reference, actor_id=actor_id, home_id=home_id
    )
    return resolved.snapshot if resolved else None


async def resolve_selection_with_source(
    settings: Settings, reference: str | None, *, actor_id: str, home_id: str
) -> ResolvedSelection | None:
    """The snapshot behind a selection reference, only for the same person and
    Home and only within its TTL. Not consumed, so a retried save after a
    network failure resolves the same place again (no double effect)."""
    if not reference or len(reference) > 64:
        return None
    redis = _redis(settings)
    try:
        raw = await redis.get(f"{SELECTION_PREFIX}{reference}")
    except RedisError as exc:
        raise SelectionUnavailableError from exc
    finally:
        await redis.aclose()
    if not raw:
        return None
    try:
        payload = json.loads(raw)
        if payload.get("actor") != actor_id or payload.get("home") != home_id:
            return None
        snapshot = LocationSnapshot.model_validate(payload.get("snapshot"))
        source = payload.get("source")
        if source is not None and not isinstance(source, dict):
            return None
        return ResolvedSelection(snapshot, source)
    except (ValueError, TypeError, AttributeError):
        return None


# --- Search ----------------------------------------------------------------------


@dataclass(frozen=True)
class SearchResult:
    state: SearchState
    results: list[dict[str, Any]]
    retry_after: int | None = None
    # More results exist beyond those returned (initial searches only).
    more_available: bool = False


def attribution_public() -> list[dict[str, str]]:
    text, url = ATTRIBUTION_SOURCES["osm"]
    return [{"text": text, "url": url}]


async def _limited(
    request: Request, settings: Settings, bucket: str, limit: int, window: int
) -> bool:
    """True when the bucket is over its limit. Redis failure raises, so the
    caller fails closed."""
    try:
        await enforce_rate_limit(request, settings, bucket, limit, window, per_client=False)
    except HTTPException as exc:
        if exc.status_code == 429:
            return True
        raise
    return False


async def search(
    db: AsyncSession,
    settings: Settings,
    request: Request,
    *,
    actor_id: str,
    home_id: str,
    query: str,
    country_code: str | None = None,
    expanded: bool = False,
) -> SearchResult:
    """One bounded Photon search. An initial search asks for one result more
    than it shows, only to learn whether more exist (``more_available``); an
    expanded search is the one explicit "Show more places" request, bounded by
    ``max_results_expanded`` and its deployment ceiling (D-17). Both count
    against the same rate limits."""
    global _photon_circuit, _photon_circuit_endpoint
    cfg = await location_config.load(db, settings)
    base_url = location_config.photon_base_url(cfg, settings)
    if not cfg.photon_enabled or base_url is None:
        return SearchResult("unavailable", [])
    if base_url != _photon_circuit_endpoint:
        # A new destination starts with a fresh breaker: the previous
        # server's failures say nothing about this one.
        _photon_circuit = CircuitBreaker()
        _photon_circuit_endpoint = base_url

    try:
        if await _limited(
            request, settings, f"location-search-actor:{actor_id}", cfg.per_actor_per_minute, 60
        ) or await _limited(
            request, settings, f"location-search-home:{home_id}", cfg.per_home_per_minute, 60
        ):
            await _count(settings, {"rate_limited": 1})
            return SearchResult("rate_limited", [], retry_after=60)
    except (RedisError, OSError):
        return SearchResult("unavailable", [])

    if not _photon_circuit.allow():
        await _count(settings, {"circuit_open": 1})
        return SearchResult("unavailable", [])
    try:
        if await _limited(request, settings, "location-photon-global", cfg.photon_per_second, 1):
            _photon_circuit.trial_in_flight = False
            await _count(settings, {"rate_limited": 1})
            return SearchResult("rate_limited", [], retry_after=1)
    except (RedisError, OSError):
        _photon_circuit.trial_in_flight = False
        return SearchResult("unavailable", [])

    shown = cfg.max_results_expanded if expanded else cfg.max_results
    requested = shown if expanded else shown + 1
    outcome = await photon.search(
        _http(),
        base_url,
        query,
        limit=requested,
        timeout_seconds=cfg.photon_timeout_ms / 1000,
        country_code=country_code,
        lang=photon.RESULT_LANGUAGE,
    )
    _photon_circuit.record(outcome.ok)
    await _publish_circuit(settings)
    counters = {"lookups": 1, _latency_bucket(outcome.latency_ms): 1}
    if not outcome.ok:
        counters[f"failed_{outcome.failure}"] = 1
        await _count(settings, counters)
        await log.awarning("location.search_failed", provider="photon", category=outcome.failure)
        return SearchResult("unavailable", [])
    counters["succeeded" if outcome.results else "no_results"] = 1
    await _count(settings, counters)
    if not outcome.results:
        return SearchResult("no_results", [])
    more_available = not expanded and len(outcome.results) > shown
    results = outcome.results[:shown]

    try:
        references = await _store_selections(settings, actor_id, home_id, results)
    except RedisError:
        return SearchResult("unavailable", [])
    return SearchResult(
        "ok",
        [
            {
                "reference": reference,
                "name": result.name,
                "address": result.address,
                "country": result.country,
                "precision": result.precision,
                "latitude": result.lat,
                "longitude": result.lon,
            }
            for reference, result in zip(references, results, strict=True)
        ],
        more_available=more_available,
    )
