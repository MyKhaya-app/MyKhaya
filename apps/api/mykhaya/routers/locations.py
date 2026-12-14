"""Calendar location search (Location Services Release B).

Home-scoped, authenticated endpoints used only by the Calendar location field:

* ``GET  /homes/{home_id}/calendar/locations/availability`` — whether search
  is offered here, plus the client tunables (minimum query length, debounce,
  result count) and attribution. No provider is contacted.
* ``POST /homes/{home_id}/calendar/locations/search`` — one search. The query
  travels in the request body (never a MyKhaya URL), is never logged, and is
  sent only to the private Photon instance.

Both require current Home membership with the Calendar write capability
(``calendar.edit_own``), the Calendar feature and the ``location_search``
feature for this Home. Anonymous and read-only actors are refused; nothing is
ever proxied for unauthenticated or external-share access. Available on every
Calendar-eligible plan, including Free (decision D-4): no entitlement check.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.config import Settings, get_settings
from mykhaya.countries import COUNTRY_NAMES
from mykhaya.db import get_db
from mykhaya.dependencies import AuthContext, auth_context
from mykhaya.features import is_feature_enabled
from mykhaya.household_permissions import Capability, capabilities_for, require_capability
from mykhaya.location import config as location_config
from mykhaya.location import previous as previous_locations_module
from mykhaya.location import service as location_service
from mykhaya.location.snapshot import snapshot_public
from mykhaya.models import CalendarEventMember, FeatureKey, SessionKind
from mykhaya.notifications.engine import get_or_create_preferences
from mykhaya.rate_limit import enforce_rate_limit
from mykhaya.routers.calendar import (
    require_calendar_feature,
    visible_event_filters,
    visible_exception_calendar_filter,
)
from mykhaya.schemas import CountryCode, StrictModel

router = APIRouter(
    prefix="/homes",
    tags=["calendar-locations"],
    dependencies=[Depends(require_calendar_feature)],
)


class LocationSearchRequest(StrictModel):
    query: str = Field(min_length=1, max_length=200)
    # Search country (§21.17): "preferred" uses the person's own Country or
    # region (Worldwide when unset); "country" one validated code, for this
    # search only; "worldwide" none. Never changes the saved preference.
    scope: Literal["preferred", "country", "worldwide"] = "preferred"
    country_code: CountryCode = None
    # The one explicit "Show more places" request (D-17).
    expanded: bool = False


class PreviousLocationsRequest(StrictModel):
    # Empty: recent locations. Sent in the body, never in a URL; never stored.
    query: str = Field(default="", max_length=200)


class PreviousLocationSelectRequest(StrictModel):
    source_event_id: uuid.UUID
    source_exception_id: uuid.UUID | None = None


def _preferred_country(auth: AuthContext) -> str | None:
    """The person's own country, valid and adult only; else Worldwide."""
    if auth.session.kind != SessionKind.adult:
        return None
    code = auth.user.country_code
    return code if code in COUNTRY_NAMES else None


def _country(code: str | None) -> dict[str, str] | None:
    return {"code": code, "name": COUNTRY_NAMES[code]} if code else None


async def _require_location_search(home_id: uuid.UUID, auth: AuthContext, db: AsyncSession) -> None:
    await require_capability(home_id, Capability.calendar_edit_own, auth, db)
    if not await is_feature_enabled(db, FeatureKey.location_search, home_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


@router.get("/{home_id}/calendar/locations/availability")
async def location_availability(
    home_id: uuid.UUID,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    await require_capability(home_id, Capability.calendar_edit_own, auth, db)
    feature = await is_feature_enabled(db, FeatureKey.location_search, home_id)
    cfg = await location_config.load(db, settings)
    available = bool(
        feature and cfg.photon_enabled and location_config.photon_configured(cfg, settings)
    )
    return {
        "available": available,
        "min_query_length": cfg.min_query_length,
        "debounce_ms": cfg.debounce_ms,
        "max_results": cfg.max_results,
        "max_results_expanded": cfg.max_results_expanded,
        # The default search country: the person's own preference, or null
        # for Worldwide. Read here; never written by search.
        "preferred_country": _country(_preferred_country(auth)),
        "previous_locations": bool(feature and cfg.previous_locations_enabled),
        # Worldwide index (Owner deployment, §5.1); stated, never implied.
        "coverage": "worldwide",
        "attribution": location_service.attribution_public(),
    }


@router.post("/{home_id}/calendar/locations/search")
async def search_locations(
    home_id: uuid.UUID,
    body: LocationSearchRequest,
    request: Request,
    response: Response,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    await _require_location_search(home_id, auth, db)
    query = " ".join(body.query.split())
    cfg = await location_config.load(db, settings)
    if len(query) < cfg.min_query_length:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "code": "query_too_short",
                "message": f"Type at least {cfg.min_query_length} characters to search.",
            },
        )
    country: str | None
    if body.scope == "country":
        if body.country_code is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {"code": "country_required", "message": "Choose a country or region."},
            )
        country = body.country_code
    elif body.scope == "preferred":
        country = _preferred_country(auth)
    else:
        country = None
    result = await location_service.search(
        db,
        settings,
        request,
        actor_id=str(auth.user.id),
        home_id=str(home_id),
        query=query,
        country_code=country,
        expanded=body.expanded,
    )
    if result.state == "rate_limited":
        response.status_code = status.HTTP_429_TOO_MANY_REQUESTS
        if result.retry_after:
            response.headers["Retry-After"] = str(result.retry_after)
    elif result.state == "unavailable":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "state": result.state,
        "results": result.results,
        "attribution": location_service.attribution_public(),
        "retry_after": result.retry_after,
        "more_available": result.more_available,
        "country": _country(country),
    }


async def _previous_context(
    home_id: uuid.UUID, auth: AuthContext, db: AsyncSession, settings: Settings, request: Request
) -> tuple[list[Any], Any]:
    """Gates and visibility filters for previously used locations: Calendar
    write access, the location_search feature and the PCC switch (not Photon),
    a per-person rate limit, then the established Calendar visibility rules."""
    membership = await require_capability(home_id, Capability.calendar_edit_own, auth, db)
    if not await is_feature_enabled(db, FeatureKey.location_search, home_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    cfg = await location_config.load(db, settings)
    if not cfg.previous_locations_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    await enforce_rate_limit(
        request, settings, f"location-previous:{auth.user.id}", 60, 60, per_client=False
    )
    capabilities = await capabilities_for(db, membership)
    return (
        visible_event_filters(home_id, auth.user.id, capabilities),
        visible_exception_calendar_filter(home_id, auth.user.id),
    )


@router.post("/{home_id}/calendar/locations/previous")
async def previous_locations(
    home_id: uuid.UUID,
    body: PreviousLocationsRequest,
    request: Request,
    response: Response,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Locations this person used before, from Calendar events they can see
    now in this Home (§21.5). Works whether or not Photon is available."""
    event_filters, exception_filter = await _previous_context(home_id, auth, db, settings, request)
    preferences = await get_or_create_preferences(db, auth.user.id)
    declined: set[uuid.UUID] = set()
    if not preferences.show_declined_events:
        declined = set(
            (
                await db.scalars(
                    select(CalendarEventMember.event_id).where(
                        CalendarEventMember.user_id == auth.user.id,
                        CalendarEventMember.attendance_status == "declined",
                    )
                )
            ).all()
        )
    items = await previous_locations_module.list_previous(
        db,
        query=body.query,
        event_filters=event_filters,
        exception_calendar_filter=exception_filter,
        excluded_event_ids=declined,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"items": items}


@router.post("/{home_id}/calendar/locations/previous/select")
async def select_previous_location(
    home_id: uuid.UUID,
    body: PreviousLocationSelectRequest,
    request: Request,
    auth: AuthContext = Depends(auth_context),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """A server-held selection reference for a previously used place,
    issued only after rechecking that its source event is still visible.
    Saving rechecks again. No provider is contacted."""
    event_filters, exception_filter = await _previous_context(home_id, auth, db, settings, request)
    stored = await previous_locations_module.stored_place(
        db,
        source_event_id=body.source_event_id,
        source_exception_id=body.source_exception_id,
        event_filters=event_filters,
        exception_calendar_filter=exception_filter,
    )
    if not stored:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That place is no longer available.")
    reference = await location_service.reuse_selection(
        settings,
        str(auth.user.id),
        str(home_id),
        stored,
        source={
            "event_id": str(body.source_event_id),
            "exception_id": str(body.source_exception_id) if body.source_exception_id else None,
        },
    )
    if reference is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {
                "code": "location_selection_unavailable",
                "message": "We couldn't use that place right now. Save it as text or try again.",
            },
        )
    return {"reference": reference, "place": snapshot_public(stored)}
