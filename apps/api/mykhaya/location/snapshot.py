"""Structured location snapshots and the rules for changing an event's location.

A snapshot is the minimal, provider-neutral record of a place a person chose
from search results: display name, formatted address, coordinates, coarse
precision, provenance and attribution. It never holds a raw provider payload,
query text or anything about the household. It is stored beside the existing
``location_text`` label, which keeps its legacy meaning and 200-character limit.

Every Calendar write path resolves a requested change through
``resolve_event_location`` (whole events and new series) or
``resolve_occurrence_location`` (a single recurring occurrence), so create,
update, copy, the future-split and shared edits all follow one rule set
(docs/architecture/location-services.md §8):

* An older client that sends no ``location_intent`` keeps the existing snapshot
  only while ``location_text`` is unchanged; any text change drops it,
  because a legacy request cannot distinguish a rename from a new place.
* ``unchanged`` keeps the current snapshot even if the label text changed
  (an explicit rename never loses the place).
* ``select`` attaches a snapshot resolved server-side from a short-lived
  selection reference; client-sent coordinates are never trusted.
* ``manual`` stores the label as independent text with no snapshot.
* ``clear`` removes label and snapshot. For one occurrence it is the explicit
  ``clear`` mode, distinct from ``inherit`` (approved decision D-8).
* ``reset`` returns one occurrence to the series location; on a whole-series
  or future edit it keeps the series location unchanged.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from mykhaya.models import LocationMode

LocationIntent = Literal["unchanged", "manual", "select", "clear", "reset"]
Provider = Literal["photon", "geoapify"]
Precision = Literal["exact", "approximate", "unknown"]

SNAPSHOT_VERSION = 1

# Attribution is stored as closed source identifiers, never free text or URLs;
# the display text and link come from this table only.
ATTRIBUTION_SOURCES: dict[str, tuple[str, str]] = {
    "osm": ("© OpenStreetMap contributors", "https://www.openstreetmap.org/copyright"),
}


class LocationSnapshot(BaseModel):
    """The stored shape (calendar_events.location_snapshot and
    calendar_event_exceptions.location_snapshot). Bounded and strict."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    v: Literal[1] = 1
    provider: Provider
    name: str = Field(min_length=1, max_length=200)
    address: str | None = Field(default=None, max_length=512)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    precision: Precision = "unknown"
    ref: str | None = Field(default=None, max_length=64)
    attribution: tuple[str, ...] = ("osm",)
    selected_at: datetime

    @field_validator("lat", "lon")
    @classmethod
    def finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Coordinates must be finite numbers")
        return value

    @field_validator("attribution")
    @classmethod
    def known_sources(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(source not in ATTRIBUTION_SOURCES for source in value):
            raise ValueError("Unknown attribution source")
        return value

    @field_validator("selected_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("selected_at must be timezone-aware")
        return value.astimezone(UTC)

    def stored(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def parse_snapshot(value: object) -> LocationSnapshot | None:
    """A stored snapshot, or None when absent or (defensively) malformed.
    A malformed row never breaks reading an event; it is simply not shown."""
    if not isinstance(value, dict):
        return None
    try:
        return LocationSnapshot.model_validate(value)
    except ValidationError:
        return None


# --- Effective location of a recurring occurrence -----------------------------


@dataclass(frozen=True)
class EffectiveLocation:
    text: str | None
    snapshot: dict[str, Any] | None
    # None for a non-recurring event or an occurrence without an exception;
    # otherwise how this occurrence relates to the series.
    mode: LocationMode | None


def exception_mode(mode: LocationMode | str | None, exception_text: str | None) -> LocationMode:
    """The mode to act on. A legacy 'inherit' row that carries its own label
    (written before the column existed, or by an older API during a
    deployment) means 'replace', exactly as NULL-means-inherit did before."""
    resolved = LocationMode(mode) if mode is not None else LocationMode.inherit
    if resolved == LocationMode.inherit and exception_text is not None:
        return LocationMode.replacement
    return resolved


def effective_location(
    series_text: str | None,
    series_snapshot: dict[str, Any] | None,
    exception: Any | None,
) -> EffectiveLocation:
    if exception is None:
        return EffectiveLocation(series_text, series_snapshot, None)
    mode = exception_mode(
        getattr(exception, "location_mode", None), getattr(exception, "location_text", None)
    )
    if mode == LocationMode.clear:
        return EffectiveLocation(None, None, mode)
    if mode == LocationMode.replacement:
        return EffectiveLocation(
            exception.location_text, getattr(exception, "location_snapshot", None), mode
        )
    return EffectiveLocation(series_text, series_snapshot, mode)


# --- Resolving a requested change ----------------------------------------------


class LocationChangeError(ValueError):
    """A requested location change that is not allowed. Safe to show."""


@dataclass(frozen=True)
class ResolvedLocation:
    text: str | None
    snapshot: dict[str, Any] | None


@dataclass(frozen=True)
class ResolvedOccurrenceLocation:
    mode: LocationMode
    text: str | None
    snapshot: dict[str, Any] | None


def _label(text: str | None) -> str | None:
    if text is None:
        return None
    label = " ".join(text.split())
    return label or None


def _selected_label(text: str | None, selected: LocationSnapshot) -> str:
    return (_label(text) or selected.name)[:200]


def resolve_event_location(
    *,
    intent: LocationIntent | None,
    requested_text: str | None,
    current_text: str | None,
    current_snapshot: dict[str, Any] | None,
    selected: LocationSnapshot | None,
) -> ResolvedLocation:
    """The label and snapshot to store on a whole event (create, series
    update, the new series of a future split, a shared-event update)."""
    if intent is None:
        if requested_text == current_text:
            return ResolvedLocation(requested_text, current_snapshot)
        return ResolvedLocation(requested_text, None)
    if intent == "unchanged":
        if _label(requested_text) is None:
            # Clearing the label always clears the place behind it.
            return ResolvedLocation(None, None)
        return ResolvedLocation(requested_text, current_snapshot)
    if intent == "manual":
        return ResolvedLocation(requested_text, None)
    if intent == "select":
        if selected is None:
            raise LocationChangeError("That location selection has expired. Search again.")
        return ResolvedLocation(_selected_label(requested_text, selected), selected.stored())
    if intent == "clear":
        return ResolvedLocation(None, None)
    # "reset" (use the series location) on a whole-series or future edit means
    # the series location itself is kept exactly as it is.
    return ResolvedLocation(current_text, current_snapshot)


def resolve_occurrence_location(
    *,
    intent: LocationIntent | None,
    requested_text: str | None,
    series_text: str | None,
    series_snapshot: dict[str, Any] | None,
    existing: Any | None,
    selected: LocationSnapshot | None,
    clear_allowed: bool,
) -> ResolvedOccurrenceLocation:
    """The mode, label and snapshot for one recurring occurrence's exception
    row (approved recurrence contract, decision D-8)."""
    current = effective_location(series_text, series_snapshot, existing)
    current_mode = current.mode or LocationMode.inherit

    if intent is None:
        # Legacy client: NULL means inherit (unchanged legacy semantics); any
        # label is an override. Keep the place only when the label is the one
        # already shown for this occurrence.
        # Exactly the pre-Location-Services behaviour: a label is stored as
        # this occurrence's own override even when it equals the series one.
        if requested_text is None:
            return ResolvedOccurrenceLocation(LocationMode.inherit, None, None)
        snapshot = current.snapshot if requested_text == current.text else None
        return ResolvedOccurrenceLocation(LocationMode.replacement, requested_text, snapshot)
    if intent == "reset":
        return ResolvedOccurrenceLocation(LocationMode.inherit, None, None)
    if intent == "clear":
        if not clear_allowed:
            raise LocationChangeError(
                "Removing the location from a single occurrence isn't available yet."
            )
        return ResolvedOccurrenceLocation(LocationMode.clear, None, None)
    if intent == "unchanged":
        if requested_text == current.text:
            # The label shown for this occurrence was not touched: keep its
            # state exactly (inherit stays inherit, clear stays clear).
            if current_mode == LocationMode.replacement:
                return ResolvedOccurrenceLocation(current_mode, current.text, current.snapshot)
            return ResolvedOccurrenceLocation(current_mode, None, None)
        if _label(requested_text) is None:
            raise LocationChangeError(
                "To remove the location from this occurrence, choose Remove location."
            )
        if current_mode == LocationMode.inherit and requested_text == series_text:
            return ResolvedOccurrenceLocation(LocationMode.inherit, None, None)
        # A rename (or keeping a replaced label) keeps the place, copied from
        # the series when this occurrence previously inherited it.
        return ResolvedOccurrenceLocation(
            LocationMode.replacement, requested_text, current.snapshot
        )
    if intent == "manual":
        if _label(requested_text) is None:
            raise LocationChangeError("Enter a location, or choose Remove location.")
        return ResolvedOccurrenceLocation(LocationMode.replacement, requested_text, None)
    # select
    if selected is None:
        raise LocationChangeError("That location selection has expired. Search again.")
    return ResolvedOccurrenceLocation(
        LocationMode.replacement, _selected_label(requested_text, selected), selected.stored()
    )


def snapshot_public(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
    """The consumer-facing view of a stored snapshot (EventOccurrence)."""
    parsed = parse_snapshot(snapshot)
    if parsed is None:
        return None
    return {
        "name": parsed.name,
        "address": parsed.address,
        "latitude": parsed.lat,
        "longitude": parsed.lon,
        "precision": parsed.precision,
        "provider": parsed.provider,
        "attribution": [
            {"text": ATTRIBUTION_SOURCES[source][0], "url": ATTRIBUTION_SOURCES[source][1]}
            for source in parsed.attribution
        ],
    }
