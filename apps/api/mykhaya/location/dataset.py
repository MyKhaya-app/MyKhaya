"""Photon dataset freshness (Location Services Release B.1, D-20;
docs/architecture/location-services.md §21.8).

The scheduled ``location.photon`` check calls ``refresh_if_due`` after its
search. At most once every ``REFRESH_INTERVAL`` it reads Photon's ``/status``
(the data's last-update date), with the same transport rules as searches: one
bounded GET, no redirects, no retries, nothing logged but a category. The
result is stored in its own ``PlatformSetting`` row, so the audited
configuration row is never touched and opening PCC causes no Photon request.

Freshness is an internal diagnostic only. It never changes a check result,
monitoring state, alert or the public status page.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mykhaya.models import PlatformSetting

log = structlog.get_logger()

SETTING_KEY = "location_photon_dataset"
STATUS_PATH = "/status"
MAX_STATUS_BYTES = 4 * 1024
REFRESH_INTERVAL = timedelta(hours=6)
UNCONFIRMED_AFTER = timedelta(hours=24)
# Field names Photon has used for the data date, most specific first. The
# installed version (1.3.0) is to be confirmed against a live reply; any
# other shape is reported as Unknown, never guessed.
DATE_FIELDS = ("import_date", "data_date", "date")

Freshness = Literal["current", "aging", "stale", "unknown"]


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip() or len(value) > 40:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC)
    return parsed.date()


def data_date_from_status(payload: Any) -> date | None:
    """The dataset date from a /status reply, or None when absent or unclear."""
    if not isinstance(payload, dict):
        return None
    for field in DATE_FIELDS:
        found = _parse_date(payload.get(field))
        if found is not None:
            return found
    return None


async def fetch_data_date(
    client: httpx.AsyncClient, base_url: str, timeout_seconds: float
) -> tuple[date | None, str | None]:
    """(data date, failure category). Never raises for provider failures."""
    try:
        async with client.stream(
            "GET", f"{base_url}{STATUS_PATH}", timeout=timeout_seconds, follow_redirects=False
        ) as response:
            if response.status_code != 200:
                return None, "http_status"
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_STATUS_BYTES:
                    return None, "oversized"
    except httpx.TimeoutException:
        return None, "timeout"
    except httpx.HTTPError:
        return None, "connectivity"
    try:
        payload = json.loads(bytes(body))
    except ValueError:
        return None, "malformed"
    found = data_date_from_status(payload)
    return (found, None) if found else (None, "no_date")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


async def refresh_if_due(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    base_url: str,
    *,
    now: datetime,
    timeout_seconds: float,
) -> None:
    """Read /status when the last attempt is older than REFRESH_INTERVAL and
    store the outcome. Never raises; failures leave the previous date."""
    try:
        async with session_factory() as db:
            row = await db.scalar(select(PlatformSetting).where(PlatformSetting.key == SETTING_KEY))
            record = dict(row.value) if row and isinstance(row.value, dict) else {}
            last_attempt = _when(record.get("last_attempt_at"))
            if last_attempt is not None and now - last_attempt < REFRESH_INTERVAL:
                return
        found, failure = await fetch_data_date(client, base_url, timeout_seconds)
        async with session_factory() as db:
            row = await db.scalar(
                select(PlatformSetting).where(PlatformSetting.key == SETTING_KEY).with_for_update()
            )
            record = dict(row.value) if row and isinstance(row.value, dict) else {}
            last_attempt = _when(record.get("last_attempt_at"))
            if last_attempt is not None and now - last_attempt < REFRESH_INTERVAL:
                return  # another runner got there first
            record["last_attempt_at"] = _iso(now)
            if found is not None:
                record["data_date"] = found.isoformat()
                record["last_success_at"] = _iso(now)
                record["last_failure_category"] = None
            else:
                record["last_failure_category"] = failure
            if row is None:
                db.add(PlatformSetting(key=SETTING_KEY, value=record))
            else:
                row.value = record
            await db.commit()
    except Exception:  # noqa: BLE001 - a diagnostic must never break monitoring
        log.warning("location.dataset_freshness_record_failed")


def classify(record: Any, now: datetime) -> dict[str, Any]:
    """The PCC view of the stored record: data date, age in days, last
    successful check and status. Current up to 14 days, Aging 15-30, Stale
    over 30, Unknown without a reliable date (D-20)."""
    record = record if isinstance(record, dict) else {}
    data_date = _parse_date(record.get("data_date"))
    last_success = _when(record.get("last_success_at"))
    last_attempt = _when(record.get("last_attempt_at"))
    status: Freshness = "unknown"
    age_days: int | None = None
    if data_date is not None:
        age_days = max(0, (now.date() - data_date).days)
        status = "current" if age_days <= 14 else "aging" if age_days <= 30 else "stale"
    return {
        "data_date": data_date.isoformat() if data_date else None,
        "age_days": age_days,
        "status": status,
        "last_success_at": _iso(last_success),
        "last_attempt_at": _iso(last_attempt),
        "last_failure_category": record.get("last_failure_category"),
        # The date shown has not been reconfirmed for a day.
        "unconfirmed": bool(
            data_date is not None
            and (last_success is None or now - last_success > UNCONFIRMED_AFTER)
        ),
    }
