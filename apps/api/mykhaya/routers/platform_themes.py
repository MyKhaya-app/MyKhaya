"""Platform Control Centre: Platform → Themes (registered app themes).

Every operator role may read; only Owner and Administrator may change
anything, and every change needs recent authentication, an audit reason of
at least ten characters and explicit confirmation (SensitiveActionRequest).
A refused change writes no audit record and changes nothing.

There is no create-theme endpoint and no field that accepts CSS, HTML,
scripts, URLs or artwork: themes are implemented and approved in code
(mykhaya.themes.THEMES). Classic MyKhaya is protected server-side. The
global `app_themes` switch stays where it already lives, PCC → Modules &
Features (PUT /platform/modules/app_themes); this router only reports it.

These routes live under /platform, so they inherit the Control Centre's
session, CSRF and network-allowlist protection. No new public endpoint.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya import themes
from mykhaya.config import Settings, get_settings
from mykhaya.db import get_db
from mykhaya.entitlements import PLAN_DEFINITIONS
from mykhaya.models import FeatureFlag, FeatureKey, PlatformTheme
from mykhaya.module_registry import module_definition
from mykhaya.notifications.quiet_hours import effective_timezone
from mykhaya.platform_audit import platform_audit
from mykhaya.platform_schemas import SensitiveActionRequest
from mykhaya.platform_security import PlatformContext, require_recent_auth, require_roles
from mykhaya.routers.platform import ALL_ROLES, OPERATORS
from mykhaya.theme_admin import (
    MAX_WINDOWS_PER_THEME,
    ThemeAdminError,
    activation_status,
    change_window,
    set_activation,
    set_theme_enabled,
    theme_windows,
    window_values,
)
from mykhaya.themes import (
    MAX_EVALUATION_TTL,
    SEASONAL_THEMES_ENTITLEMENT,
    THEMES,
    ActivationMode,
    AvailabilityReason,
    AvailabilityWindow,
    ThemeKey,
    ThemeState,
    ThemeWindowError,
    WindowKind,
    availability,
    availability_reason,
    local_midnight,
    validate_window,
)

router = APIRouter(prefix="/platform/themes", tags=["platform-themes"])


class ThemeEnabledUpdate(SensitiveActionRequest):
    enabled: bool


class ThemeActivationUpdate(SensitiveActionRequest):
    """How eligible people get the theme. Invite and automatic are
    authorised for one seasonal occurrence (the current one, or else the
    next); see mykhaya.theme_admin.set_activation."""

    activation_mode: ActivationMode
    # Automatic activation only: also show the seasonal welcome. Invitation
    # always shows it (the welcome is the invitation).
    welcome_enabled: bool = False


class ThemeWindowRequest(SensitiveActionRequest):
    """One availability window. Annual windows use months and days; dated
    windows use local dates. Start inclusive, end exclusive."""

    kind: WindowKind
    start_month: int | None = Field(default=None, ge=1, le=12)
    start_day: int | None = Field(default=None, ge=1, le=31)
    end_month: int | None = Field(default=None, ge=1, le=12)
    end_day: int | None = Field(default=None, ge=1, le=31)
    start_date: date | None = None
    end_date: date | None = None

    def window(self) -> AvailabilityWindow:
        return AvailabilityWindow(
            kind=self.kind,
            start_month=self.start_month,
            start_day=self.start_day,
            end_month=self.end_month,
            end_day=self.end_day,
            start_date=self.start_date,
            end_date=self.end_date,
        )


def _theme(theme_key: str) -> ThemeKey:
    try:
        return ThemeKey(theme_key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That theme is not registered.") from exc


def _refusal(exc: ThemeAdminError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


def _iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


async def _theme_payload(
    db: AsyncSession, key: ThemeKey, now: datetime, settings: Settings
) -> dict[str, Any]:
    definition = THEMES[key]
    zone = effective_timezone(None, settings.default_timezone)
    today = now.astimezone(zone).date()
    base: dict[str, Any] = {
        "key": key.value,
        "name": definition.name,
        "description": definition.description,
        "version": definition.version,
        "category": "seasonal" if definition.seasonal else "standard",
        "protected": definition.protected,
        "window_kinds": [kind.value for kind in definition.window_kinds],
        "activation_policy": "explicit_selection" if definition.seasonal else "default",
    }
    policy_names = {
        ActivationMode.manual: "explicit_selection",
        ActivationMode.invite: "invitation",
        ActivationMode.automatic: "automatic",
    }
    if not definition.seasonal:
        return {
            **base,
            "enabled": True,
            "selections_reset_at": None,
            "updated_at": None,
            "permitted": None,
            "windows": [],
            "availability": {"reason": "always", "available_until": None, "available_from": None},
            "entitlement": None,
        }
    permitted = definition.permitted
    assert permitted is not None
    row = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == key.value))
    windows = await theme_windows(db, key)
    state = ThemeState(
        enabled=bool(row.enabled) if row is not None else False,
        windows=tuple(item[1] for item in windows),
        selections_reset_at=row.selections_reset_at if row is not None else None,
    )
    reason, available_from = availability_reason(key, state, today, entitled=True)
    occurrence = availability(key, state, today)
    activation = activation_status(key, row, today)
    base["activation_policy"] = policy_names[ActivationMode(str(activation["effective_mode"]))]
    window_rows = []
    for stored, window in windows:
        try:
            validate_window(key, window)
            valid = True
        except ThemeWindowError:
            valid = False
        window_rows.append(
            {
                "id": str(stored.id),
                **window_values(window),
                "valid": valid,
                # Covers today's reference date; `current` additionally
                # needs the theme to be enabled.
                "covers_today": valid and window.occurrence_containing(today) is not None,
                "current": valid
                and window.occurrence_containing(today) is not None
                and state.enabled,
                "updated_at": _iso(stored.updated_at),
            }
        )
    return {
        **base,
        "configured": row is not None,
        "enabled": state.enabled,
        "selections_reset_at": _iso(state.selections_reset_at),
        "updated_at": _iso(row.updated_at) if row is not None else None,
        "permitted": {
            "start_month": permitted.start.month,
            "start_day": permitted.start.day,
            "end_month": permitted.end.month,
            "end_day": permitted.end.day,
        },
        "windows": window_rows,
        "max_windows": MAX_WINDOWS_PER_THEME,
        "activation": activation,
        "availability": {
            "reason": reason.value,
            "available_until": (
                _iso(local_midnight(occurrence.end, zone))
                if reason == AvailabilityReason.available
                and occurrence is not None
                and occurrence.end is not None
                else None
            ),
            "available_from": _iso(available_from),
        },
        "entitlement": {
            "key": SEASONAL_THEMES_ENTITLEMENT,
            "plans": [
                {
                    "plan": plan.value,
                    "included": bool(definition_.booleans.get(SEASONAL_THEMES_ENTITLEMENT)),
                }
                for plan, definition_ in PLAN_DEFINITIONS.items()
            ],
        },
    }


@router.get("")
async def list_themes(
    context: PlatformContext = Depends(require_roles(*ALL_ROLES)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    now = themes.utc_now()
    flag = await db.scalar(select(FeatureFlag).where(FeatureFlag.key == FeatureKey.app_themes))
    zone = effective_timezone(None, settings.default_timezone)
    return {
        "evaluated_at": now.isoformat(),
        "reference_timezone": zone.key,
        "reference_date": now.astimezone(zone).date().isoformat(),
        "max_propagation_minutes": int(MAX_EVALUATION_TTL.total_seconds() // 60),
        "can_manage": context.administrator.role in OPERATORS,
        "feature": {
            "key": FeatureKey.app_themes.value,
            "enabled": bool(flag.enabled) if flag is not None else False,
            "release_state": (
                flag.release_state
                if flag is not None and flag.release_state
                else module_definition(FeatureKey.app_themes.value).release_state.value
            ),
        },
        "themes": [await _theme_payload(db, key, now, settings) for key in THEMES],
    }


@router.put("/{theme_key}")
async def update_theme(
    theme_key: str,
    body: ThemeEnabledUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Enable or disable a seasonal theme. Disabling is also the emergency
    kill switch: it resets every existing selection of the theme in the same
    transaction, and re-enabling never reverses that."""
    require_recent_auth(context, settings)
    key = _theme(theme_key)
    now = themes.utc_now()
    try:
        change = await set_theme_enabled(db, key, body.enabled, context.administrator.id, now)
    except ThemeAdminError as exc:
        await db.rollback()
        raise _refusal(exc) from exc
    row = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == key.value))
    platform_audit(
        db,
        request,
        context,
        "app_theme.enabled" if body.enabled else "app_theme.disabled",
        "app_theme",
        target_id=row.id if row is not None else None,
        reason=body.reason,
        previous={
            "theme": key.value,
            "enabled": change.previous_enabled,
            "selections_reset_at": _iso(change.previous_reset_at),
        },
        new={
            "theme": key.value,
            "enabled": change.enabled,
            "selections_reset": change.selections_reset,
            "selections_reset_at": _iso(change.reset_at),
        },
    )
    await db.commit()
    return await _theme_payload(db, key, now, settings)


@router.put("/{theme_key}/activation")
async def update_theme_activation(
    theme_key: str,
    body: ThemeActivationUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Set how eligible people get a seasonal theme: Manual (each person
    chooses it), Invite (a one-off welcome invites them) or Automatic (on
    without a stored choice, until they return to Classic). Never changes
    the theme switch, its windows, anyone's stored choice, opt-out or
    welcome acknowledgement, and never any native app icon."""
    require_recent_auth(context, settings)
    key = _theme(theme_key)
    now = themes.utc_now()
    zone = effective_timezone(None, settings.default_timezone)
    try:
        change = await set_activation(
            db,
            key,
            body.activation_mode,
            body.welcome_enabled,
            context.administrator.id,
            now.astimezone(zone).date(),
        )
    except ThemeAdminError as exc:
        await db.rollback()
        raise _refusal(exc) from exc
    row = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == key.value))
    platform_audit(
        db,
        request,
        context,
        "app_theme.activation_updated",
        "app_theme",
        target_id=row.id if row is not None else None,
        reason=body.reason,
        previous={
            "theme": key.value,
            "activation_mode": change.previous_mode.value,
            "season_starts_on": _iso(change.previous_season),
            "welcome_enabled": change.previous_welcome_enabled,
        },
        new={
            "theme": key.value,
            "activation_mode": change.mode.value,
            "season_starts_on": _iso(change.season),
            "welcome_enabled": change.welcome_enabled,
        },
    )
    await db.commit()
    return await _theme_payload(db, key, now, settings)


def _window_audit(
    key: ThemeKey, window: AvailabilityWindow | None, reset_at: datetime | None
) -> dict[str, Any] | None:
    if window is None:
        return None
    return {"theme": key.value, **window_values(window), "selections_reset_at": _iso(reset_at)}


async def _apply_window_change(
    key: ThemeKey,
    window_id: uuid.UUID | None,
    window: AvailabilityWindow | None,
    reason: str,
    action: str,
    request: Request,
    context: PlatformContext,
    db: AsyncSession,
    settings: Settings,
) -> dict[str, Any]:
    now = themes.utc_now()
    zone = effective_timezone(None, settings.default_timezone)
    try:
        change = await change_window(
            db,
            key,
            window_id=window_id,
            window=window,
            administrator_id=context.administrator.id,
            now=now,
            reference_today=now.astimezone(zone).date(),
        )
    except ThemeAdminError as exc:
        await db.rollback()
        raise _refusal(exc) from exc
    previous = _window_audit(key, change.previous, change.previous_reset_at)
    new = _window_audit(key, change.window, change.reset_at)
    if new is not None:
        new["selections_reset"] = change.selections_reset
    elif previous is not None:
        new = {
            "theme": key.value,
            "deleted": True,
            "selections_reset": change.selections_reset,
            "selections_reset_at": _iso(change.reset_at),
        }
    platform_audit(
        db,
        request,
        context,
        action,
        "app_theme_window",
        target_id=change.window_id,
        reason=reason,
        previous=previous,
        new=new,
    )
    await db.commit()
    return await _theme_payload(db, key, now, settings)


@router.post("/{theme_key}/windows", status_code=status.HTTP_201_CREATED)
async def create_window(
    theme_key: str,
    body: ThemeWindowRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    key = _theme(theme_key)
    return await _apply_window_change(
        key,
        None,
        body.window(),
        body.reason,
        "app_theme.window_created",
        request,
        context,
        db,
        settings,
    )


@router.put("/{theme_key}/windows/{window_id}")
async def update_window(
    theme_key: str,
    window_id: uuid.UUID,
    body: ThemeWindowRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    key = _theme(theme_key)
    return await _apply_window_change(
        key,
        window_id,
        body.window(),
        body.reason,
        "app_theme.window_updated",
        request,
        context,
        db,
        settings,
    )


@router.delete("/{theme_key}/windows/{window_id}")
async def delete_window(
    theme_key: str,
    window_id: uuid.UUID,
    body: SensitiveActionRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_recent_auth(context, settings)
    key = _theme(theme_key)
    return await _apply_window_change(
        key,
        window_id,
        None,
        body.reason,
        "app_theme.window_deleted",
        request,
        context,
        db,
        settings,
    )
