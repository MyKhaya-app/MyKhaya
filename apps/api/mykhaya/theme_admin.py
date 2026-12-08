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

Every mutation locks the theme's row first; the consumer selection path
share-locks the same rows (mykhaya.themes.update_user_preferences), so a
selection and a change are always applied one after the other.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.models import PlatformTheme, PlatformThemeWindow, UserThemePreference
from mykhaya.themes import (
    THEMES,
    ActivationMode,
    AnnualRange,
    AvailabilityWindow,
    MonthDay,
    Occurrence,
    ThemeKey,
    ThemeState,
    ThemeWindowError,
    WindowKind,
    availability,
    effective_activation_mode,
    next_season_of,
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
