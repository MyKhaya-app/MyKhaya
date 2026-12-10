"""Platform Control Centre management of registered app themes.

See docs/architecture/app-themes.md ("Platform Control Centre: Themes").

Operators can only switch a *registered seasonal* theme on or off and manage
its availability windows. They cannot create a theme or supply CSS, HTML,
scripts, URLs or artwork, and Classic MyKhaya is protected: it has no row,
no schedule and no switch.

Rules enforced here (server-side, whatever the client sends):

* Windows are validated by mykhaya.themes.validate_window: whole local
  dates, start inclusive, end exclusive, within the theme's registered
  permitted range (Christmas: 1 December to 1 January), never permanent for
  a seasonal theme.
* A window may not duplicate or overlap another window of the same theme
  (adjacent windows are fine because ends are exclusive), and a dated window
  that has already ended in the reference timezone is refused.
* Disabling a theme resets every existing selection of it
  (`selections_reset_at`), so re-enabling never revives an old choice.
  The boundary only ever moves forward.
* A schedule change that removes any currently-available or future day also
  resets selections, for the same reason. Adding availability never does.

The seasonal themes enablement policy and its one-time action are managed
at the end of this module (see the section comment there).

Every mutation locks the theme's row first; the consumer selection path
share-locks the same rows (mykhaya.themes.update_user_preferences), so a
selection and a change are always applied one after the other.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import ColumnElement, and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya import themes as theme_rules
from mykhaya.entitlements import (
    PLAN_DEFINITIONS,
    effective_plan_sql_filter,
    explain_user_entitlement,
)
from mykhaya.ids import uuid7
from mykhaya.models import (
    Group,
    HomeSubscription,
    Membership,
    PlatformAdministrator,
    PlatformSetting,
    PlatformTheme,
    PlatformThemeWindow,
    UserSeasonalEnablementGrant,
    UserSeasonalThemeState,
    UserSeasonalWelcomeAcknowledgement,
    UserThemePreference,
)
from mykhaya.themes import (
    SEASONAL_ENABLEMENT_SETTING_KEY,
    SEASONAL_THEMES_ENTITLEMENT,
    THEMES,
    USER_CONTROLLED,
    ActivationMode,
    AnnualRange,
    AvailabilityWindow,
    MonthDay,
    Occurrence,
    SeasonalEnablementMode,
    SeasonalEnablementPolicy,
    ThemeKey,
    ThemeState,
    ThemeWindowError,
    WindowKind,
    availability,
    current_welcome_revision,
    effective_activation_mode,
    next_season_of,
    parse_enablement_policy,
    season_of,
    validate_window,
)

# Bounds the per-request evaluation work and keeps a schedule reviewable.
MAX_WINDOWS_PER_THEME = 12

# How far ahead a schedule change is checked for removed availability. A
# year and a little covers every annual window's next occurrence.
_REMOVAL_HORIZON = timedelta(days=400)


class ThemeAdminError(ValueError):
    """A refused change. `status` is the HTTP status the router returns."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def window_from_row(row: PlatformThemeWindow) -> AvailabilityWindow:
    return AvailabilityWindow(
        kind=WindowKind(row.kind),
        start_month=row.start_month,
        start_day=row.start_day,
        end_month=row.end_month,
        end_day=row.end_day,
        start_date=row.start_date,
        end_date=row.end_date,
    )


def window_values(window: AvailabilityWindow) -> dict[str, object]:
    """A window as plain values (for audit records and API responses)."""
    return {
        "kind": window.kind.value,
        "start_month": window.start_month,
        "start_day": window.start_day,
        "end_month": window.end_month,
        "end_day": window.end_day,
        "start_date": window.start_date.isoformat() if window.start_date else None,
        "end_date": window.end_date.isoformat() if window.end_date else None,
    }


def _dated_occurrence(window: AvailabilityWindow) -> Occurrence:
    assert window.start_date is not None
    if window.kind == WindowKind.single_day:
        return Occurrence(window.start_date, window.start_date + timedelta(days=1))
    assert window.end_date is not None
    return Occurrence(window.start_date, window.end_date)


def _annual_occurrence_in(window: AvailabilityWindow, season: Occurrence) -> Occurrence | None:
    """The occurrence of an annual window that falls in one concrete season."""
    assert window.start_month and window.start_day and window.end_month and window.end_day
    annual = AnnualRange(
        MonthDay(window.start_month, window.start_day), MonthDay(window.end_month, window.end_day)
    )
    for year in (season.start.year, season.start.year + 1):
        occurrence = annual.occurrence_containing(annual.start.in_year(year))
        if occurrence is not None:
            clipped = occurrence.intersect(season)
            if clipped is not None:
                return clipped
    return None


def windows_overlap(theme: ThemeKey, a: AvailabilityWindow, b: AvailabilityWindow) -> bool:
    """Whether two valid windows of `theme` share at least one local date.

    Both windows lie inside the theme's permitted range, so they are compared
    within concrete seasons: the season of a dated window, or two reference
    seasons (one spanning a leap February) when both are annual."""
    permitted = THEMES[theme].permitted
    assert permitted is not None
    dated = [w for w in (a, b) if w.kind != WindowKind.annual]
    if len(dated) == 2:
        return _dated_occurrence(a).intersect(_dated_occurrence(b)) is not None
    if len(dated) == 1:
        fixed = _dated_occurrence(dated[0])
        annual = b if dated[0] is a else a
        season = permitted.occurrence_containing(fixed.start)
        if season is None:
            return False
        occurrence = _annual_occurrence_in(annual, season)
        return occurrence is not None and occurrence.intersect(fixed) is not None
    for year in (2025, 2027):
        season = permitted.occurrence_containing(permitted.start.in_year(year))
        assert season is not None
        first = _annual_occurrence_in(a, season)
        second = _annual_occurrence_in(b, season)
        if first is not None and second is not None and first.intersect(second) is not None:
            return True
    return False


def check_window(
    theme: ThemeKey,
    window: AvailabilityWindow,
    others: list[tuple[uuid.UUID, AvailabilityWindow]],
    reference_today: date,
) -> None:
    """Every rule a new or changed window must satisfy. `others` are the
    theme's other windows (excluding the one being changed)."""
    try:
        validate_window(theme, window)
    except ThemeWindowError as exc:
        raise ThemeAdminError(422, str(exc)) from exc
    if window.kind in (WindowKind.single_day, WindowKind.one_off):
        end = _dated_occurrence(window).end
        if end is not None and end <= reference_today:
            raise ThemeAdminError(422, "That window has already ended.")
    for _, other in others:
        if other == window:
            raise ThemeAdminError(409, "An identical window already exists.")
    for _, other in others:
        try:
            validate_window(theme, other)
        except ThemeWindowError:
            # A stored row the evaluator already ignores cannot conflict.
            continue
        if windows_overlap(theme, window, other):
            raise ThemeAdminError(
                409, "That window overlaps an existing window. Change or delete that one instead."
            )


def removes_availability(
    theme: ThemeKey, before: ThemeState, after: ThemeState, from_day: date
) -> bool:
    """Whether `after` makes the theme unavailable on any date from
    `from_day` onward (within the horizon) that `before` made available."""
    day = from_day
    end = from_day + _REMOVAL_HORIZON
    while day < end:
        if availability(theme, before, day) is not None and availability(theme, after, day) is None:
            return True
        day += timedelta(days=1)
    return False


async def next_reset_boundary(
    db: AsyncSession, theme: ThemeKey, row: PlatformTheme, now: datetime
) -> datetime:
    """A reset instant at or after every selection of `theme` recorded so
    far, never earlier than the previous boundary.

    Using the latest stored `selected_at` (not only this process's clock)
    means a selection committed just before the reset is always covered,
    whatever the clock skew between API processes. The caller holds the
    theme row lock, so no selection can be in flight."""
    latest = await db.scalar(
        select(func.max(UserThemePreference.selected_at)).where(
            UserThemePreference.selected_theme == theme.value
        )
    )
    candidates = [now]
    if latest is not None:
        candidates.append(latest)
    if row.selections_reset_at is not None:
        candidates.append(row.selections_reset_at)
    return max(candidates)


async def lock_theme_row(db: AsyncSession, theme: ThemeKey) -> PlatformTheme:
    """The theme's configuration row, locked for update. Created (disabled)
    when missing, so a registered seasonal theme can always be managed."""
    definition = THEMES[theme]
    if definition.protected:
        raise ThemeAdminError(
            409, f"{definition.name} is permanent and cannot be disabled, scheduled or overridden."
        )
    row = await db.scalar(
        select(PlatformTheme).where(PlatformTheme.theme_key == theme.value).with_for_update()
    )
    if row is None:
        await db.execute(
            insert(PlatformTheme)
            .values(id=uuid.uuid4(), theme_key=theme.value, enabled=False)
            .on_conflict_do_nothing(index_elements=[PlatformTheme.theme_key])
        )
        row = await db.scalar(
            select(PlatformTheme).where(PlatformTheme.theme_key == theme.value).with_for_update()
        )
    assert row is not None
    return row


async def theme_windows(
    db: AsyncSession, theme: ThemeKey
) -> list[tuple[PlatformThemeWindow, AvailabilityWindow]]:
    rows = (
        await db.scalars(
            select(PlatformThemeWindow)
            .where(PlatformThemeWindow.theme_key == theme.value)
            .order_by(PlatformThemeWindow.created_at, PlatformThemeWindow.id)
        )
    ).all()
    result: list[tuple[PlatformThemeWindow, AvailabilityWindow]] = []
    for row in rows:
        try:
            result.append((row, window_from_row(row)))
        except ValueError:
            continue
    return result


@dataclass(frozen=True)
class EnabledChange:
    previous_enabled: bool
    enabled: bool
    previous_reset_at: datetime | None
    reset_at: datetime | None

    @property
    def selections_reset(self) -> bool:
        return self.reset_at != self.previous_reset_at


@dataclass(frozen=True)
class ActivationChange:
    previous_mode: ActivationMode
    previous_season: date | None
    previous_welcome_enabled: bool
    mode: ActivationMode
    season: date | None
    welcome_enabled: bool


@dataclass(frozen=True)
class WelcomeReissue:
    season: date
    previous_revision: int
    revision: int
    reissued_at: datetime


def _welcome_state(
    row: PlatformTheme | None, windows: tuple[AvailabilityWindow, ...]
) -> ThemeState:
    stored = ActivationMode(row.activation_mode) if row is not None else ActivationMode.manual
    return ThemeState(
        enabled=bool(row.enabled) if row is not None else False,
        windows=windows,
        activation_mode=stored,
        activation_season_starts_on=row.activation_season_starts_on if row is not None else None,
        welcome_enabled=bool(row.welcome_enabled) if row is not None else False,
        welcome_revision=int(row.welcome_revision or 0) if row is not None else 0,
        welcome_revision_season_starts_on=(
            row.welcome_revision_season_starts_on if row is not None else None
        ),
    )


def reissue_refusal(theme: ThemeKey, state: ThemeState, today: date) -> str | None:
    """Why the welcome cannot be reissued today, or None when it can.

    Only a welcome that can currently be offered: the theme is enabled and
    available, in a season under Invite or Automatic (never Manual), and
    under Automatic the welcome is switched on."""
    definition = THEMES[theme]
    if definition.welcome_template is None:
        return f"{definition.name} has no welcome wording."
    if not state.enabled:
        return f"{definition.name} is switched off."
    season = season_of(theme, today)
    if season is None or availability(theme, state, today) is None:
        return f"{definition.name} is not available today."
    mode = effective_activation_mode(theme, state, today)
    if mode == ActivationMode.manual:
        return "Reissuing needs Invite or Automatic activation for this season."
    if mode == ActivationMode.automatic and not state.welcome_enabled:
        return "The welcome is switched off for Automatic activation."
    return None


async def welcome_status(
    db: AsyncSession, theme: ThemeKey, row: PlatformTheme | None, today: date
) -> dict[str, object]:
    """The welcome announcement as PCC shows it: the revision in force for
    the current season, the aggregate number of acknowledgements of that
    revision (acknowledgements only, not deliveries or the eligible
    population), the last reissue and whether a reissue is possible now."""
    windows = tuple(window for _, window in await theme_windows(db, theme))
    state = _welcome_state(row, windows)
    season = season_of(theme, today)
    revision = current_welcome_revision(state, season) if season is not None else 0
    acknowledgements = 0
    if season is not None:
        if revision == 0:
            acknowledgements = int(
                await db.scalar(
                    select(func.count())
                    .select_from(UserSeasonalThemeState)
                    .where(
                        UserSeasonalThemeState.theme_key == theme.value,
                        UserSeasonalThemeState.season_starts_on == season,
                        UserSeasonalThemeState.welcomed_at.is_not(None),
                    )
                )
                or 0
            )
        else:
            acknowledgements = int(
                await db.scalar(
                    select(func.count())
                    .select_from(UserSeasonalWelcomeAcknowledgement)
                    .where(
                        UserSeasonalWelcomeAcknowledgement.theme_key == theme.value,
                        UserSeasonalWelcomeAcknowledgement.season_starts_on == season,
                        UserSeasonalWelcomeAcknowledgement.revision == revision,
                    )
                )
                or 0
            )
    current_reissue = revision > 0 and row is not None
    reissued_by = None
    if current_reissue and row is not None and row.welcome_reissued_by is not None:
        reissued_by = await db.scalar(
            select(PlatformAdministrator.display_name).where(
                PlatformAdministrator.id == row.welcome_reissued_by
            )
        )
    return {
        "season_starts_on": season.isoformat() if season is not None else None,
        "revision": revision,
        "acknowledgements": acknowledgements,
        "reissued_at": (
            row.welcome_reissued_at.isoformat()
            if current_reissue and row is not None and row.welcome_reissued_at is not None
            else None
        ),
        "reissued_by": reissued_by if current_reissue else None,
        "reissue_refusal": reissue_refusal(theme, state, today),
    }


async def reissue_welcome(
    db: AsyncSession,
    theme: ThemeKey,
    administrator_id: uuid.UUID,
    now: datetime,
    today: date,
    expected_season: date,
    expected_revision: int,
) -> WelcomeReissue:
    """Reissue the seasonal welcome to everyone eligible: one new revision
    for the current seasonal occurrence. The caller audits and commits.

    Writes nothing per person: eligibility is evaluated when the welcome is
    offered. Never changes the theme switch, windows, activation, welcome
    switch, wording, anyone's preference, grant, opt-out or earlier
    acknowledgement. The theme row is locked (lock_theme_row) and the
    reviewed season and revision must still be current, so concurrent or
    repeated confirmations add exactly one revision, and a review from
    another season can never reissue this one."""
    row = await lock_theme_row(db, theme)
    windows = tuple(window for _, window in await theme_windows(db, theme))
    state = _welcome_state(row, windows)
    refusal = reissue_refusal(theme, state, today)
    if refusal is not None:
        raise ThemeAdminError(409, refusal)
    season = season_of(theme, today)
    assert season is not None
    previous = current_welcome_revision(state, season)
    if expected_season != season or expected_revision != previous:
        raise ThemeAdminError(
            409, "The welcome announcement has changed since you reviewed it. Review it again."
        )
    row.welcome_revision = previous + 1
    row.welcome_revision_season_starts_on = season
    row.welcome_reissued_at = now
    row.welcome_reissued_by = administrator_id
    row.updated_by = administrator_id
    await db.flush()
    return WelcomeReissue(season, previous, previous + 1, now)


def activation_status(theme: ThemeKey, row: PlatformTheme | None, today: date) -> dict[str, object]:
    """What PCC shows for a theme's activation on the reference date: the
    stored decision, the mode actually in force, and whether an earlier
    authorisation has lapsed (its season is over, so Manual applies)."""
    stored = ActivationMode(row.activation_mode) if row is not None else ActivationMode.manual
    season = row.activation_season_starts_on if row is not None else None
    state = ThemeState(
        enabled=bool(row.enabled) if row is not None else False,
        activation_mode=stored,
        activation_season_starts_on=season,
    )
    upcoming = next_season_of(theme, today)
    effective = effective_activation_mode(theme, state, today)
    return {
        "mode": stored.value,
        "season_starts_on": season.isoformat() if season is not None else None,
        "effective_mode": effective.value,
        # Authorised for a season that has ended: Manual applies until PCC
        # authorises another season. Authorised for one not yet started:
        # pending.
        "lapsed": stored != ActivationMode.manual
        and season is not None
        and upcoming is not None
        and season < upcoming,
        "pending": stored != ActivationMode.manual
        and season is not None
        and upcoming is not None
        and season == upcoming
        and effective == ActivationMode.manual,
        "next_season_starts_on": upcoming.isoformat() if upcoming is not None else None,
        "welcome_enabled": bool(row.welcome_enabled) if row is not None else False,
        "welcome_template": THEMES[theme].welcome_template,
    }


async def set_activation(
    db: AsyncSession,
    theme: ThemeKey,
    mode: ActivationMode,
    welcome_enabled: bool,
    administrator_id: uuid.UUID,
    reference_today: date,
) -> ActivationChange:
    """Set how eligible people get a seasonal theme. The caller audits and
    commits.

    Invitation and automatic activation are authorised for exactly one
    seasonal occurrence: the season containing the reference date, or else
    the next one. When that season ends the mode in force is Manual again
    (worked out at evaluation time, so nothing needs to run at the end of
    the season) and it never recurs without a new decision. Manual stores no
    season. A request that changes nothing is refused."""
    row = await lock_theme_row(db, theme)
    if THEMES[theme].welcome_template is None and (
        mode == ActivationMode.invite or welcome_enabled
    ):
        raise ThemeAdminError(409, f"{THEMES[theme].name} has no welcome wording.")
    season = None if mode == ActivationMode.manual else next_season_of(theme, reference_today)
    if mode != ActivationMode.manual and season is None:
        raise ThemeAdminError(409, f"{THEMES[theme].name} has no season to authorise.")
    previous_mode = ActivationMode(row.activation_mode)
    previous_season = row.activation_season_starts_on
    previous_welcome = bool(row.welcome_enabled)
    if (previous_mode, previous_season, previous_welcome) == (mode, season, welcome_enabled):
        raise ThemeAdminError(409, "Nothing would change.")
    row.activation_mode = mode.value
    row.activation_season_starts_on = season
    row.welcome_enabled = welcome_enabled
    row.updated_by = administrator_id
    await db.flush()
    return ActivationChange(
        previous_mode, previous_season, previous_welcome, mode, season, welcome_enabled
    )


async def set_theme_enabled(
    db: AsyncSession,
    theme: ThemeKey,
    enabled: bool,
    administrator_id: uuid.UUID,
    now: datetime,
) -> EnabledChange:
    """Switch a seasonal theme on or off. The caller audits and commits.

    Disabling resets every existing selection. Enabling never touches the
    reset boundary, so selections made before a disable stay invalid. A
    request that changes nothing is refused (and resets nothing)."""
    row = await lock_theme_row(db, theme)
    previous_enabled = bool(row.enabled)
    previous_reset = row.selections_reset_at
    if previous_enabled == enabled:
        raise ThemeAdminError(
            409, f"{THEMES[theme].name} is already {'enabled' if enabled else 'disabled'}."
        )
    row.enabled = enabled
    row.updated_by = administrator_id
    if not enabled:
        row.selections_reset_at = await next_reset_boundary(db, theme, row, now)
    await db.flush()
    return EnabledChange(previous_enabled, enabled, previous_reset, row.selections_reset_at)


@dataclass(frozen=True)
class WindowChange:
    window_id: uuid.UUID
    previous: AvailabilityWindow | None
    window: AvailabilityWindow | None
    previous_reset_at: datetime | None
    reset_at: datetime | None

    @property
    def selections_reset(self) -> bool:
        return self.reset_at != self.previous_reset_at


def _state(row: PlatformTheme, windows: list[AvailabilityWindow]) -> ThemeState:
    return ThemeState(
        enabled=bool(row.enabled),
        windows=tuple(windows),
        selections_reset_at=row.selections_reset_at,
    )


async def change_window(
    db: AsyncSession,
    theme: ThemeKey,
    *,
    window_id: uuid.UUID | None,
    window: AvailabilityWindow | None,
    administrator_id: uuid.UUID,
    now: datetime,
    reference_today: date,
) -> WindowChange:
    """Create (`window_id` None), replace, or delete (`window` None) one
    availability window. The caller audits and commits."""
    row = await lock_theme_row(db, theme)
    existing = await theme_windows(db, theme)
    target = None
    if window_id is not None:
        target = next((item for item in existing if item[0].id == window_id), None)
        if target is None:
            raise ThemeAdminError(404, "That window does not exist.")
    others = [(item[0].id, item[1]) for item in existing if item is not target]
    if window is not None:
        if target is None and len(existing) >= MAX_WINDOWS_PER_THEME:
            raise ThemeAdminError(
                409, f"A theme can have at most {MAX_WINDOWS_PER_THEME} availability windows."
            )
        check_window(theme, window, others, reference_today)
        if target is not None and target[1] == window:
            raise ThemeAdminError(409, "That window is unchanged.")
    before = _state(row, [item[1] for item in existing])
    after = _state(row, [w for _, w in others] + ([window] if window is not None else []))
    previous_reset = row.selections_reset_at
    # Dates are local: starting a day before today's UTC date covers every
    # timezone in which today has not yet begun.
    if removes_availability(theme, before, after, now.date() - timedelta(days=1)):
        row.selections_reset_at = await next_reset_boundary(db, theme, row, now)
    values = window_values(window) if window is not None else None
    if target is None:
        assert window is not None and values is not None
        new_row = PlatformThemeWindow(
            id=uuid.uuid4(),
            theme_key=theme.value,
            kind=window.kind.value,
            start_month=window.start_month,
            start_day=window.start_day,
            end_month=window.end_month,
            end_day=window.end_day,
            start_date=window.start_date,
            end_date=window.end_date,
            updated_by=administrator_id,
        )
        db.add(new_row)
        changed_id = new_row.id
    elif window is None:
        await db.delete(target[0])
        changed_id = target[0].id
    else:
        stored = target[0]
        stored.kind = window.kind.value
        stored.start_month = window.start_month
        stored.start_day = window.start_day
        stored.end_month = window.end_month
        stored.end_day = window.end_day
        stored.start_date = window.start_date
        stored.end_date = window.end_date
        stored.updated_by = administrator_id
        changed_id = stored.id
    row.updated_by = administrator_id
    await db.flush()
    return WindowChange(
        window_id=changed_id,
        previous=target[1] if target is not None else None,
        window=window,
        previous_reset_at=previous_reset,
        reset_at=row.selections_reset_at,
    )


# --- Seasonal themes enablement (ADR 0015 amendment, Owner 2026-12-08) ---------------
#
# The global policy is one platform_settings row (SEASONAL_ENABLEMENT_SETTING_KEY),
# written only here. The one-time "Enable for all eligible users" action records
# the people it includes in user_seasonal_enablement_grants. Neither ever changes
# a preference row, an opt-out, a welcome acknowledgement or an icon.
#
# Lock order, everywhere: the policy row (FOR UPDATE) first, then preference rows
# (FOR SHARE, ordered by id). The consumer path locks only its own preference
# row, then the theme rows, and reads the policy without locking it, so there is
# no cycle.

# The most historical switch-offs the action resolves in one transaction. Each
# candidate (person, Home) pair is decided by the authoritative resolver, so
# above this the review reports the exact switch-off count but does not resolve
# eligibility, and the action is refused rather than applied to part of the
# population.
MAX_ENABLEMENT_POPULATION = 5000
_RESOLUTION_BATCH = 500


@dataclass(frozen=True)
class EnablementImpact:
    """What "Enable for all eligible users" would do now. Counts only, never
    identities."""

    # Exact: people whose stored switch is off and was set by themselves.
    explicit_off: int
    # Whether eligibility was resolved (False above MAX_ENABLEMENT_POPULATION).
    resolved: bool
    # Exact when resolved, else None: of explicit_off, entitled to seasonal
    # themes in at least one Home now (they would be included).
    eligible: int | None
    # explicit_off - eligible when resolved: not entitled anywhere now.
    excluded: int | None
    # People included in the current action (it would be replaced).
    currently_granted: int
    limit: int = MAX_ENABLEMENT_POPULATION


@dataclass(frozen=True)
class EnablementPolicyChange:
    previous: SeasonalEnablementPolicy
    policy: SeasonalEnablementPolicy
    grants_removed: int


@dataclass(frozen=True)
class EnablementAction:
    previous: SeasonalEnablementPolicy
    policy: SeasonalEnablementPolicy
    explicit_off: int
    granted: int
    excluded: int
    superseded_grants_removed: int


def policy_value(policy: SeasonalEnablementPolicy) -> dict[str, object]:
    """The stored (and audited) form of a policy."""
    return {
        "mode": policy.mode.value,
        "action_id": str(policy.action_id) if policy.action_id is not None else None,
        "action_at": policy.action_at.isoformat() if policy.action_at is not None else None,
        "action_grants": policy.action_grants,
    }


async def lock_enablement_row(db: AsyncSession, administrator_id: uuid.UUID) -> PlatformSetting:
    """Lock the policy row, creating it as User controlled first if it does
    not exist yet. Concurrent first writers cannot both create it (unique
    key, ON CONFLICT DO NOTHING); every writer then waits on the same row
    lock, so policy changes and actions apply one after the other. A refused
    change rolls back, so the creation never outlives it."""
    await db.execute(
        insert(PlatformSetting)
        .values(
            id=uuid7(),
            key=SEASONAL_ENABLEMENT_SETTING_KEY,
            value=policy_value(USER_CONTROLLED),
            updated_by=administrator_id,
        )
        .on_conflict_do_nothing(index_elements=[PlatformSetting.key])
    )
    row = await db.scalar(
        select(PlatformSetting)
        .where(PlatformSetting.key == SEASONAL_ENABLEMENT_SETTING_KEY)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def _count_grants(db: AsyncSession) -> int:
    return int(await db.scalar(select(func.count()).select_from(UserSeasonalEnablementGrant)) or 0)


async def _delete_grants(db: AsyncSession) -> int:
    """Remove every grant (only the current action's can exist). Touches no
    other table."""
    result = await db.execute(delete(UserSeasonalEnablementGrant))
    return int(getattr(result, "rowcount", 0) or 0)


def _explicit_off(at: datetime | None = None) -> ColumnElement[bool]:
    """A switch-off the person made themselves, at or before `at` when
    given. The review and the action use the same rule, so a decision
    stamped after an earlier action (mykhaya.themes.update_user_preferences)
    is counted by neither until the clock has passed it."""
    condition = and_(
        UserThemePreference.seasonal_themes_enabled.is_(False),
        UserThemePreference.seasonal_themes_changed_at.is_not(None),
    )
    if at is not None:
        condition = and_(condition, UserThemePreference.seasonal_themes_changed_at <= at)
    return condition


async def _count_explicit_off(db: AsyncSession, at: datetime) -> int:
    return int(
        await db.scalar(
            select(func.count()).select_from(UserThemePreference).where(_explicit_off(at))
        )
        or 0
    )


async def _entitled_somewhere(db: AsyncSession, user_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Of `user_ids`, those entitled to seasonal themes in at least one Home
    now. Every decision is mykhaya.entitlements.explain_user_entitlement's.
    Homes whose effective plan cannot include the entitlement are skipped
    first with the existing SQL mirror of the effective-plan rule
    (effective_plan_sql_filter), as a narrowing only: a skipped Home could
    never pass the resolver, so nobody is excluded who would be entitled."""
    plans = [
        plan
        for plan, definition in PLAN_DEFINITIONS.items()
        if definition.booleans.get(SEASONAL_THEMES_ENTITLEMENT)
    ]
    entitled: set[uuid.UUID] = set()
    if not plans:
        return entitled
    for start in range(0, len(user_ids), _RESOLUTION_BATCH):
        batch = user_ids[start : start + _RESOLUTION_BATCH]
        pairs = (
            await db.execute(
                select(Membership.user_id, Membership.group_id)
                .join(Group, Group.id == Membership.group_id)
                .outerjoin(HomeSubscription, HomeSubscription.group_id == Group.id)
                .where(
                    Membership.user_id.in_(batch),
                    Membership.removed_at.is_(None),
                    or_(*(effective_plan_sql_filter(plan) for plan in plans)),
                )
                .order_by(Membership.user_id, Membership.group_id)
            )
        ).all()
        for user_id, home_id in pairs:
            if user_id in entitled:
                continue
            decision = await explain_user_entitlement(
                db, user_id, home_id, SEASONAL_THEMES_ENTITLEMENT
            )
            if decision is not None:
                entitled.add(user_id)
    return entitled


async def enablement_impact(db: AsyncSession) -> EnablementImpact:
    """The review before "Enable for all eligible users". Exact counts, or
    an explicitly unresolved eligibility above the limit; never an
    estimate."""
    now = theme_rules.utc_now()
    explicit_off = await _count_explicit_off(db, now)
    granted = await _count_grants(db)
    if explicit_off > MAX_ENABLEMENT_POPULATION:
        return EnablementImpact(explicit_off, False, None, None, granted)
    ids = list(
        (
            await db.scalars(
                select(UserThemePreference.user_id)
                .where(_explicit_off(now))
                .order_by(UserThemePreference.user_id)
            )
        ).all()
    )
    eligible = len(await _entitled_somewhere(db, ids))
    return EnablementImpact(len(ids), True, eligible, len(ids) - eligible, granted)


async def set_enablement_mode(
    db: AsyncSession, mode: SeasonalEnablementMode, administrator_id: uuid.UUID
) -> EnablementPolicyChange:
    """Change the global policy. The caller audits and commits.

    Returning to User controlled ends the current enablement action: its
    grants are deleted in the same transaction, so everyone it included is
    back to their own stored switch, and choosing Enabled by default again
    starts with no action. A request that changes nothing is refused."""
    row = await lock_enablement_row(db, administrator_id)
    previous = parse_enablement_policy(row.value)
    if previous.mode == mode:
        raise ThemeAdminError(409, "Nothing would change.")
    # Either direction starts without an action: an action exists only while
    # Enabled by default, and is never carried across a policy change.
    removed = await _delete_grants(db)
    policy = SeasonalEnablementPolicy(mode=mode)
    row.value = policy_value(policy)
    row.updated_by = administrator_id
    await db.flush()
    return EnablementPolicyChange(previous, policy, removed)


async def apply_enable_all(
    db: AsyncSession,
    administrator_id: uuid.UUID,
    expected_eligible: int,
) -> EnablementAction:
    """Perform "Enable for all eligible users", atomically. The caller
    audits and commits; any refusal or failure rolls everything back, so a
    partial population is never active.

    1. Lock the policy row; refuse unless the policy is Enabled by default.
    2. Share-lock every historical switch-off (ordered by id). A consumer
       update in flight on one of them finishes first; a later one waits for
       this transaction and then reads the new action, so it is stamped
       after it (mykhaya.themes.update_user_preferences).
    3. Take the action instant now, after the locks, and keep the
       switch-offs at or before it.
    4. Keep those entitled to seasonal themes in at least one Home now (the
       existing resolver). Nobody is included on the strength of a later
       upgrade, sponsorship or membership.
    5. Refuse if that population differs from the one reviewed.
    6. Replace any earlier action's grants and record the new action."""
    row = await lock_enablement_row(db, administrator_id)
    previous = parse_enablement_policy(row.value)
    if previous.mode != SeasonalEnablementMode.enabled_by_default:
        raise ThemeAdminError(
            409,
            "Enable for all eligible users is available only while seasonal themes are "
            "Enabled by default.",
        )
    candidates = (
        await db.execute(
            select(UserThemePreference.user_id, UserThemePreference.seasonal_themes_changed_at)
            .where(_explicit_off())
            .order_by(UserThemePreference.id)
            .with_for_update(read=True)
        )
    ).all()
    # The theme evaluation clock (mykhaya.themes.utc_now), after the locks.
    action_at = theme_rules.utc_now()
    historical = [
        user_id
        for user_id, changed_at in candidates
        if changed_at is not None and changed_at <= action_at
    ]
    if len(historical) > MAX_ENABLEMENT_POPULATION:
        raise ThemeAdminError(
            409,
            f"More than {MAX_ENABLEMENT_POPULATION} people have switched seasonal themes off, "
            "so their eligibility cannot be resolved in one action.",
        )
    eligible = sorted(await _entitled_somewhere(db, historical))
    if len(eligible) != expected_eligible:
        raise ThemeAdminError(
            409,
            f"The people affected have changed since the review ({len(eligible)} now, "
            f"{expected_eligible} reviewed). Review the impact again.",
        )
    removed = await _delete_grants(db)
    action_id = uuid7()
    for start in range(0, len(eligible), _RESOLUTION_BATCH):
        await db.execute(
            insert(UserSeasonalEnablementGrant),
            [
                {"id": uuid7(), "user_id": user_id, "action_id": action_id}
                for user_id in eligible[start : start + _RESOLUTION_BATCH]
            ],
        )
    policy = SeasonalEnablementPolicy(
        SeasonalEnablementMode.enabled_by_default, action_id, action_at, len(eligible)
    )
    row.value = policy_value(policy)
    row.updated_by = administrator_id
    await db.flush()
    return EnablementAction(
        previous,
        policy,
        explicit_off=len(historical),
        granted=len(eligible),
        excluded=len(historical) - len(eligible),
        superseded_grants_removed=removed,
    )
