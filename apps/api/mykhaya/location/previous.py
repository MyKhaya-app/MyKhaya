"""Previously used locations for the Calendar location field (Location Services
Release B.1; docs/architecture/location-services.md §21.5).

Derived on request from the Calendar records the person can see now: series
locations (``calendar_events``) and single-occurrence replacements
(``calendar_event_exceptions`` with mode ``replace``). There is no separate
table, catalogue or search history, and nothing typed here is stored.

Visibility comes from the caller as SQL filters (``routers.calendar.
visible_event_filters`` and ``visible_exception_calendar_filter``), so these
rules are the same ones the rest of Calendar applies. Every query is bounded:
the newest ``CANDIDATE_LIMIT`` matching rows of each kind, ranked and
deduplicated here.

A manual location is returned as manual text only. A chosen place is returned
as name and address only; its coordinates are never sent here, and choosing
it goes through a server-held selection reference (``select``), after the
source event is rechecked.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.location.snapshot import parse_snapshot
from mykhaya.models import CalendarEvent, CalendarEventException, LocationMode

CANDIDATE_LIMIT = 500
RECENT_LIMIT = 5
MATCH_LIMIT = 3


@dataclass(frozen=True)
class PreviousLocation:
    kind: Literal["place", "manual"]
    label: str
    name: str | None
    address: str | None
    source_event_id: uuid.UUID
    source_exception_id: uuid.UUID | None
    used_at: datetime
    rank: int

    def public(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "label": self.label,
            "name": self.name,
            "address": self.address,
            "source_event_id": str(self.source_event_id),
            "source_exception_id": str(self.source_exception_id)
            if self.source_exception_id
            else None,
        }


def _fold(value: str | None) -> str:
    return " ".join((value or "").split()).casefold()


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _rank(term: str, label: str, name: str | None, address: str | None) -> int | None:
    """0 exact label, 1 label starts with, 2 a word starts with, 3 contains
    (label, place name or address); None when nothing matches."""
    if not term:
        return 0
    folded = _fold(label)
    if folded == term:
        return 0
    if folded.startswith(term):
        return 1
    haystacks = [folded, _fold(name), _fold(address)]
    if any(word.startswith(term) for text in haystacks for word in text.split()):
        return 2
    if any(term in text for text in haystacks):
        return 3
    return None


def _key(kind: str, label: str, snapshot: Any) -> tuple[Any, ...]:
    if kind == "place" and snapshot is not None:
        if snapshot.ref:
            return ("place", snapshot.provider, snapshot.ref)
        return (
            "place",
            _fold(snapshot.name),
            _fold(snapshot.address),
            round(snapshot.lat, 5),
            round(snapshot.lon, 5),
        )
    return ("manual", _fold(label))


async def list_previous(
    db: AsyncSession,
    *,
    query: str,
    event_filters: list[ColumnElement[bool]],
    exception_calendar_filter: ColumnElement[bool],
    excluded_event_ids: set[uuid.UUID] | None = None,
) -> list[dict[str, Any]]:
    """Up to RECENT_LIMIT recent locations for an empty query, or up to
    MATCH_LIMIT matches while typing, newest use first within each rank."""
    term = _fold(query)
    text_filter: list[ColumnElement[bool]] = []
    exception_text_filter: list[ColumnElement[bool]] = []
    if term:
        pattern = _like(term)
        text_filter.append(
            or_(
                CalendarEvent.location_text.ilike(pattern, escape="\\"),
                CalendarEvent.location_snapshot["name"].as_string().ilike(pattern, escape="\\"),
                CalendarEvent.location_snapshot["address"].as_string().ilike(pattern, escape="\\"),
            )
        )
        exception_text_filter.append(
            or_(
                CalendarEventException.location_text.ilike(pattern, escape="\\"),
                CalendarEventException.location_snapshot["name"]
                .as_string()
                .ilike(pattern, escape="\\"),
                CalendarEventException.location_snapshot["address"]
                .as_string()
                .ilike(pattern, escape="\\"),
            )
        )
    excluded = excluded_event_ids or set()

    series = (
        await db.execute(
            select(
                CalendarEvent.id,
                CalendarEvent.location_text,
                CalendarEvent.location_snapshot,
                CalendarEvent.updated_at,
            )
            .where(*event_filters, CalendarEvent.location_text.isnot(None), *text_filter)
            .order_by(CalendarEvent.updated_at.desc())
            .limit(CANDIDATE_LIMIT)
        )
    ).all()
    occurrences = (
        await db.execute(
            select(
                CalendarEventException.id,
                CalendarEventException.event_id,
                CalendarEventException.location_text,
                CalendarEventException.location_snapshot,
                CalendarEventException.updated_at,
            )
            .join(CalendarEvent, CalendarEvent.id == CalendarEventException.event_id)
            .where(
                *event_filters,
                exception_calendar_filter,
                CalendarEventException.is_deleted.is_(False),
                CalendarEventException.location_mode == LocationMode.replacement,
                CalendarEventException.location_text.isnot(None),
                *exception_text_filter,
            )
            .order_by(CalendarEventException.updated_at.desc())
            .limit(CANDIDATE_LIMIT)
        )
    ).all()

    candidates: list[PreviousLocation] = []
    snapshots: dict[int, Any] = {}

    def add(
        event_id: uuid.UUID,
        exception_id: uuid.UUID | None,
        text: str | None,
        stored: Any,
        used_at: datetime,
    ) -> None:
        if event_id in excluded:
            return
        label = " ".join((text or "").split())
        if not label:
            return
        snapshot = parse_snapshot(stored)
        name = snapshot.name if snapshot else None
        address = snapshot.address if snapshot else None
        rank = _rank(term, label, name, address)
        if rank is None:
            return
        item = PreviousLocation(
            kind="place" if snapshot else "manual",
            label=label[:200],
            name=name,
            address=address,
            source_event_id=event_id,
            source_exception_id=exception_id,
            used_at=used_at,
            rank=rank,
        )
        snapshots[id(item)] = snapshot
        candidates.append(item)

    for row in series:
        add(row.id, None, row.location_text, row.location_snapshot, row.updated_at)
    for row in occurrences:
        add(row.event_id, row.id, row.location_text, row.location_snapshot, row.updated_at)

    candidates.sort(key=lambda item: (item.rank, -item.used_at.timestamp()))
    seen: set[tuple[Any, ...]] = set()
    chosen: list[dict[str, Any]] = []
    limit = MATCH_LIMIT if term else RECENT_LIMIT
    for item in candidates:
        key = _key(item.kind, item.label, snapshots[id(item)])
        if key in seen:
            continue
        seen.add(key)
        chosen.append(item.public())
        if len(chosen) >= limit:
            break
    return chosen


async def stored_place(
    db: AsyncSession,
    *,
    source_event_id: uuid.UUID,
    source_exception_id: uuid.UUID | None,
    event_filters: list[ColumnElement[bool]],
    exception_calendar_filter: ColumnElement[bool],
) -> dict[str, Any] | None:
    """The stored place snapshot behind a previously used location, re-read
    under the caller's current visibility rules. None when the source is gone,
    no longer visible, or carries no place (a manual location)."""
    if source_exception_id is None:
        return await db.scalar(
            select(CalendarEvent.location_snapshot).where(
                CalendarEvent.id == source_event_id, *event_filters
            )
        )
    return await db.scalar(
        select(CalendarEventException.location_snapshot)
        .join(CalendarEvent, CalendarEvent.id == CalendarEventException.event_id)
        .where(
            CalendarEventException.id == source_exception_id,
            CalendarEventException.event_id == source_event_id,
            CalendarEventException.is_deleted.is_(False),
            CalendarEventException.location_mode == LocationMode.replacement,
            exception_calendar_filter,
            *event_filters,
        )
    )
