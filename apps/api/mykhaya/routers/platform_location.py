"""PCC Settings → Location Services (approved decision D-5).

Operational configuration and visibility only — never household content:
no queries, addresses, coordinates, events, Homes or people. The private
Photon destination (scheme, private IP literal, port) is managed here
(decision D-13), bounded by the deployment's private service network
allowlist, which is shown read-only. Geoapify is shown as locked: it cannot be
enabled until the agreed compliance approvals exist and its adapter ships
(decision D-9).

Every role can read. Owner and Administrator can change the operational
settings within the deployment ceilings; only the Owner can change the
destination (where customer searches are sent). Every change needs recent
authentication, a reason and an explicit confirmation, and is
platform-audited with the before/after values. The global
``location_search`` switch stays in Modules & Features.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya import private_networks
from mykhaya.config import Settings, get_settings
from mykhaya.db import get_db
from mykhaya.features import platform_feature_enabled
from mykhaya.location import config as location_config
from mykhaya.location import dataset as location_dataset
from mykhaya.location import service as location_service
from mykhaya.models import FeatureKey, MonitorComponent, PlatformRole, PlatformSetting
from mykhaya.monitoring.state import effective_state
from mykhaya.platform_audit import platform_audit
from mykhaya.platform_schemas import SensitiveActionRequest
from mykhaya.platform_security import PlatformContext, require_recent_auth, require_roles
from mykhaya.routers.platform import ALL_ROLES, OPERATORS
from mykhaya.status_aggregation import runner_is_fresh

router = APIRouter(prefix="/platform/location-services", tags=["platform-location"])

MONITOR_KEYS = ("location.photon", "location.lookup")


class LocationServicesUpdate(SensitiveActionRequest, location_config.LocationServicesSettings):
    """The full settings plus the existing sensitive-action reason/confirmation."""


def _ceilings(settings: Settings) -> dict[str, int]:
    return {
        "photon_timeout_ms": settings.location_max_photon_timeout_ms,
        "max_results_expanded": settings.location_max_expanded_results,
        "per_actor_per_minute": settings.location_max_actor_per_minute,
        "per_home_per_minute": settings.location_max_home_per_minute,
        "photon_per_second": settings.location_max_photon_per_second,
    }


async def _row(db: AsyncSession) -> PlatformSetting | None:
    return await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == location_config.SETTING_KEY)
    )


async def _dataset_row(db: AsyncSession) -> Any:
    row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == location_dataset.SETTING_KEY)
    )
    return row.value if row else None


async def _monitoring(db: AsyncSession) -> dict[str, Any]:
    now = datetime.now(UTC)
    runner_fresh = await runner_is_fresh(db, now)
    rows = {
        row.key: row
        for row in (
            await db.scalars(select(MonitorComponent).where(MonitorComponent.key.in_(MONITOR_KEYS)))
        ).all()
    }
    result: dict[str, Any] = {}
    for key in MONITOR_KEYS:
        row = rows.get(key)
        result[key] = (
            None
            if row is None
            else {
                "state": effective_state(row, now, runner_fresh=runner_fresh),
                "confidence": row.confidence,
                "public_visible": row.public_visible,
                "last_checked_at": row.last_checked_at,
                "last_success_at": row.last_success_at,
                "last_latency_ms": row.last_latency_ms,
                "last_failure_category": row.last_failure_category,
            }
        )
    return result


async def _view(db: AsyncSession, settings: Settings) -> dict[str, Any]:
    row = await _row(db)
    stored = await location_config.load_stored(db)
    return {
        "environment": settings.environment,
        "feature_enabled": await platform_feature_enabled(db, FeatureKey.location_search),
        "settings": stored.model_dump(),
        "effective": location_config.effective(stored, settings).model_dump(),
        "ceilings": _ceilings(settings),
        "endpoint_problem": location_config.endpoint_problem(stored, settings),
        "allowed_networks": private_networks.policy(settings).public(),
        "providers": [
            {
                "key": "photon",
                "name": "Photon (private)",
                "role": "primary",
                "configured": location_config.photon_configured(stored, settings),
                "enabled": stored.photon_enabled,
                "circuit": await location_service.circuit_states(settings),
            },
            {
                "key": "geoapify",
                "name": "Geoapify",
                "role": "fallback",
                "configured": False,
                "enabled": False,
                "locked": True,
                "locked_reason": (
                    "Locked until the agreed commercial, retention and privacy approvals are "
                    "recorded and the fallback is released."
                ),
            },
        ],
        "monitoring": await _monitoring(db),
        # Read from the stored record only: opening PCC never contacts Photon.
        "dataset": location_dataset.classify((await _dataset_row(db)), datetime.now(UTC)),
        "usage": await location_service.usage(settings),
        "updated_at": row.updated_at if row else None,
    }


@router.get("")
async def location_services(
    _: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return await _view(db, settings)


@router.put("")
async def update_location_services(
    body: LocationServicesUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    row = await _row(db)
    current = await location_config.load_stored(db)
    requested = body.model_dump(exclude={"reason", "confirmed"})
    # A Release B.1 setting the request does not carry (an older PCC page)
    # keeps its current value rather than being reset to the default.
    for field in location_config.EXTENSION_FIELDS:
        if field not in body.model_fields_set:
            requested[field] = getattr(current, field)
    value = location_config.LocationServicesSettings.model_validate(requested)
    problems = location_config.ceiling_errors(value, settings)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(problems))
    previous = current.model_dump()
    destination_changed = any(
        getattr(value, field) != getattr(current, field)
        for field in location_config.ENDPOINT_FIELDS
    )
    if destination_changed and context.administrator.role != PlatformRole.owner:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only the Owner can change the Photon server destination."
        )
    if value.photon_host:
        problem = location_config.endpoint_problem(value, settings)
        if problem is not None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    stored, extensions = location_config.split_for_storage(value)
    if row is None:
        db.add(
            PlatformSetting(
                key=location_config.SETTING_KEY,
                value=stored,
                updated_by=context.administrator.id,
            )
        )
    else:
        row.value = stored
        row.updated_by = context.administrator.id
    extensions_row = await db.scalar(
        select(PlatformSetting).where(PlatformSetting.key == location_config.EXTENSIONS_KEY)
    )
    if extensions_row is None:
        db.add(
            PlatformSetting(
                key=location_config.EXTENSIONS_KEY,
                value=extensions,
                updated_by=context.administrator.id,
            )
        )
    else:
        extensions_row.value = extensions
        extensions_row.updated_by = context.administrator.id
    platform_audit(
        db,
        request,
        context,
        (
            "location_services.destination_changed"
            if destination_changed
            else "location_services.settings_changed"
        ),
        "platform_setting",
        reason=body.reason,
        previous=previous,
        new=value.model_dump(),
    )
    await db.commit()
    return await _view(db, settings)
