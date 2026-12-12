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
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.config import Settings, get_settings
from mykhaya.db import get_db
from mykhaya.dependencies import AuthContext, auth_context
from mykhaya.features import is_feature_enabled
from mykhaya.household_permissions import Capability, require_capability
from mykhaya.location import config as location_config
from mykhaya.location import service as location_service
from mykhaya.models import FeatureKey
from mykhaya.routers.calendar import require_calendar_feature
from mykhaya.schemas import StrictModel

router = APIRouter(
    prefix="/homes",
    tags=["calendar-locations"],
    dependencies=[Depends(require_calendar_feature)],
)


class LocationSearchRequest(StrictModel):
    query: str = Field(min_length=1, max_length=200)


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
    result = await location_service.search(
        db,
        settings,
        request,
        actor_id=str(auth.user.id),
        home_id=str(home_id),
        query=query,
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
    }
