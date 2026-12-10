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

The seasonal themes enablement policy and its one-time "Enable for all
eligible users" action (/seasonal-enablement) are global seasonal controls,
not a theme's own configuration; they follow the same rules and never
change anyone's stored preference, choice, opt-out, acknowledgement or icon.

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
from mykhaya.models import FeatureFlag, FeatureKey, PlatformSetting, PlatformTheme
from mykhaya.module_registry import module_definition
from mykhaya.notifications.quiet_hours import effective_timezone
from mykhaya.notifications.templates import render_notification
from mykhaya.platform_audit import platform_audit
from mykhaya.platform_schemas import SensitiveActionRequest
from mykhaya.platform_security import PlatformContext, require_recent_auth, require_roles
from mykhaya.routers.platform import ALL_ROLES, OPERATORS
from mykhaya.theme_admin import (
    MAX_WINDOWS_PER_THEME,
    ThemeAdminError,
    activation_status,
    apply_enable_all,
    change_window,
    enablement_impact,
    policy_value,
    reissue_welcome,
    set_activation,
    set_enablement_mode,
    set_theme_enabled,
    theme_windows,
    welcome_status,
    window_values,
)
from mykhaya.themes import (
    MAX_EVALUATION_TTL,
    SEASONAL_THEMES_ENTITLEMENT,
    THEMES,
    ActivationMode,
    AvailabilityReason,
    AvailabilityWindow,
    SeasonalEnablementMode,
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


class ThemeWelcomeReissue(SensitiveActionRequest):
    """Reissue the seasonal welcome to everyone eligible. The season and
    revision reviewed must still be current (otherwise 409, nothing
    changes), so a repeated or concurrent confirmation, or a review from an
    earlier season, can never add an unintended revision."""

    expected_season_starts_on: date
    expected_revision: int = Field(ge=0)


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
    welcome = await welcome_status(db, key, row, today)
    if definition.welcome_template is not None:
        # The resolved wording people are shown (existing template registry,
        # override-aware, rendered only). Edited in Notifications → Templates.
        title, message = await render_notification(
            db, definition.welcome_template, {"theme_name": definition.name}
        )
        welcome["preview"] = {"title": title, "message": message}
    else:
        welcome["preview"] = None
    activation["welcome"] = welcome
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
        "seasonal_enablement": await _enablement_payload(db),
    }


# --- Seasonal themes enablement (seasonal themes only; not a theme's own config) ------
#
# Declared before the /{theme_key} routes so that path parameter never
# captures them ("seasonal-enablement" can never be a registered theme key).


class SeasonalEnablementUpdate(SensitiveActionRequest):
    """Set the global seasonal themes enablement policy."""

    mode: SeasonalEnablementMode


class SeasonalEnableAllRequest(SensitiveActionRequest):
    """Perform "Enable for all eligible users". `expected_eligible` is the
    count the operator reviewed; the action is refused if the population has
    changed since."""

    expected_eligible: int = Field(ge=0)


async def _enablement_payload(db: AsyncSession) -> dict[str, Any]:
    policy = await themes.load_enablement_policy(db)
    configured = (
        await db.scalar(
            select(PlatformSetting.id).where(
                PlatformSetting.key == themes.SEASONAL_ENABLEMENT_SETTING_KEY
            )
        )
        is not None
    )
    return {
        "mode": policy.mode.value,
        "configured": configured,
        "action": (
            {
                "applied_at": _iso(policy.action_at),
                "people": policy.action_grants,
            }
            if policy.has_action
            else None
        ),
        "action_available": policy.mode == SeasonalEnablementMode.enabled_by_default,
        "entitlement": {
            "key": SEASONAL_THEMES_ENTITLEMENT,
            "plans": [
                {
                    "plan": plan.value,
                    "included": bool(definition.booleans.get(SEASONAL_THEMES_ENTITLEMENT)),
                }
                for plan, definition in PLAN_DEFINITIONS.items()
            ],
        },
    }


@router.get("/seasonal-enablement/impact")
async def seasonal_enablement_impact(
    _: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """The review shown before "Enable for all eligible users": counts only,
    never identities. Exact, or explicitly unresolved above the limit."""
    impact = await enablement_impact(db)
    return {
        "explicit_off": impact.explicit_off,
        "resolved": impact.resolved,
        "eligible": impact.eligible,
        "excluded": impact.excluded,
        "currently_granted": impact.currently_granted,
        "limit": impact.limit,
    }


@router.put("/seasonal-enablement")
async def update_seasonal_enablement(
    body: SeasonalEnablementUpdate,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """User controlled or Enabled by default. Returning to User controlled
    also ends the current enablement action (its grants are removed in the
    same transaction). Never changes anyone's stored switch, choice, opt-out,
    welcome acknowledgement or icon."""
    require_recent_auth(context, settings)
    try:
        change = await set_enablement_mode(db, body.mode, context.administrator.id)
    except ThemeAdminError as exc:
        await db.rollback()
        raise _refusal(exc) from exc
    row_id = await db.scalar(
        select(PlatformSetting.id).where(
            PlatformSetting.key == themes.SEASONAL_ENABLEMENT_SETTING_KEY
        )
    )
    platform_audit(
        db,
        request,
        context,
        "app_theme.enablement_policy_updated",
        "app_theme_enablement",
        target_id=row_id,
        reason=body.reason,
        previous=policy_value(change.previous),
        new={
            **policy_value(change.policy),
            # The action ended by this change, if any.
            "action_cleared": change.previous.has_action,
            "cleared_action_id": (
                str(change.previous.action_id) if change.previous.has_action else None
            ),
            "grants_removed": change.grants_removed,
        },
    )
    await db.commit()
    return await _enablement_payload(db)


@router.post("/seasonal-enablement/enable-all")
async def enable_seasonal_themes_for_all(
    body: SeasonalEnableAllRequest,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Enable for all eligible users: switches seasonal themes on for the
    people who switched them off themselves and are entitled to them in at
    least one Home now. Overrides only switch-offs made before this action;
    anyone can switch them off again. Selects no theme, and changes no
    stored preference, opt-out, welcome acknowledgement or icon."""
    require_recent_auth(context, settings)
    try:
        action = await apply_enable_all(db, context.administrator.id, body.expected_eligible)
    except ThemeAdminError as exc:
        await db.rollback()
        raise _refusal(exc) from exc
    row_id = await db.scalar(
        select(PlatformSetting.id).where(
            PlatformSetting.key == themes.SEASONAL_ENABLEMENT_SETTING_KEY
        )
    )
    platform_audit(
        db,
        request,
        context,
        "app_theme.enable_all_applied",
        "app_theme_enablement",
        target_id=row_id,
        reason=body.reason,
        previous=policy_value(action.previous),
        new={
            **policy_value(action.policy),
            # Counts only, never identities: what the operator reviewed, and
            # what the run (which works the population out again) applied.
            "reviewed_eligible": body.expected_eligible,
            "explicit_off": action.explicit_off,
            "people_enabled": action.granted,
            "people_excluded": action.excluded,
            "superseded_action_id": (
                str(action.previous.action_id) if action.previous.has_action else None
            ),
            "superseded_grants_removed": action.superseded_grants_removed,
        },
    )
    await db.commit()
    return await _enablement_payload(db)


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


@router.post("/{theme_key}/welcome/reissue")
async def reissue_theme_welcome(
    theme_key: str,
    body: ThemeWelcomeReissue,
    request: Request,
    context: PlatformContext = Depends(require_roles(*OPERATORS)),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Reissue a seasonal theme's welcome to all eligible users: a new
    announcement revision for the current season, offered to everyone the
    welcome rules select when they are next evaluated (eligibility is
    decided then, not now). Invite or Automatic only. Never changes
    entitlement, the seasonal themes switch, grants, activation, the welcome
    switch or wording, opt-outs, choices, windows or any native app icon."""
    require_recent_auth(context, settings)
    key = _theme(theme_key)
    if not THEMES[key].seasonal:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{THEMES[key].name} has no welcome.")
    now = themes.utc_now()
    zone = effective_timezone(None, settings.default_timezone)
    try:
        reissue = await reissue_welcome(
            db,
            key,
            context.administrator.id,
            now,
            now.astimezone(zone).date(),
            body.expected_season_starts_on,
            body.expected_revision,
        )
    except ThemeAdminError as exc:
        await db.rollback()
        raise _refusal(exc) from exc
    row = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == key.value))
    platform_audit(
        db,
        request,
        context,
        "app_theme.welcome_reissued",
        "app_theme",
        target_id=row.id if row is not None else None,
        reason=body.reason,
        previous={
            "theme": key.value,
            "season_starts_on": _iso(reissue.season),
            "welcome_revision": reissue.previous_revision,
        },
        new={
            "theme": key.value,
            "season_starts_on": _iso(reissue.season),
            "welcome_revision": reissue.revision,
            "reissued_at": _iso(reissue.reissued_at),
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
