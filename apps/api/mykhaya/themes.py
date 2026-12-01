"""Personal app themes: code registry, availability windows and evaluation.

See docs/architecture/app-themes.md and ADR 0015.

Theme implementations and approved artwork live in code. The database holds
only (a) which registered seasonal themes the platform currently allows and
when (`platform_themes`, `platform_theme_windows` — environment-local platform
configuration), and (b) each person's own choice (`user_theme_preferences`).
An operator can schedule a registered theme; nothing here lets anyone create
a theme, or supply CSS, HTML, scripts, URLs or artwork.

Every decision fails closed to Classic:

* the global `app_themes` FeatureFlag is off (checked by the caller);
* the person has not switched seasonal themes on;
* no seasonal theme is selected, or the selection is for an unknown key;
* the theme is disabled (kill switch) or has no row;
* no availability window contains today (in the person's effective
  timezone), or the only windows lie outside the theme's registered
  permitted range;
* the selection was made for an earlier occurrence of the theme (so
  Christmas never reactivates by itself the following December);
* the selection predates the theme's most recent platform reset;
* the person is not entitled to seasonal themes in the active Home
  (`seasonal_themes.enabled`, Family and Ultimate — resolved only through
  mykhaya.entitlements.explain_user_entitlement). The choice itself is
  personal and is kept when an ineligible Home is active. Classic never
  needs an entitlement.

Windows are whole local dates: start inclusive, end exclusive.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.models import PlatformTheme, PlatformThemeWindow, UserThemePreference

# Upper bound on how long a client may rely on one evaluation. This is the
# documented maximum propagation time for a platform kill switch to reach an
# open, online client that never leaves the foreground (clients also
# re-evaluate on resume). There is deliberately no server-side cache: every
# evaluation reads the authoritative rows, so multiple API processes can
# never disagree about a kill switch.
MAX_EVALUATION_TTL = timedelta(minutes=15)


def utc_now() -> datetime:
    """The evaluation clock (a seam so tests can pin the date)."""
    return datetime.now(UTC)


class ThemeKey(StrEnum):
    classic = "classic"
    christmas = "christmas"


class WindowKind(StrEnum):
    annual = "annual"
    single_day = "single_day"
    one_off = "one_off"
    permanent = "permanent"


class ThemeWindowError(ValueError):
    """An availability window is malformed or outside its theme's permitted range."""


class ThemeSelectionError(ValueError):
    """A preference change was refused. `code` is a stable machine-readable reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, order=True)
class MonthDay:
    month: int
    day: int

    def __post_init__(self) -> None:
        if not 1 <= self.month <= 12:
            raise ThemeWindowError("Month must be between 1 and 12.")
        # Validate against a non-leap year: 29 February cannot be an annual
        # boundary, because it does not exist in most years.
        try:
            date(2025, self.month, self.day)
        except ValueError as exc:
            raise ThemeWindowError("That day does not exist in every year.") from exc

    def in_year(self, year: int) -> date:
        return date(year, self.month, self.day)

    @staticmethod
    def of(value: date) -> tuple[int, int]:
        return (value.month, value.day)


@dataclass(frozen=True)
class Occurrence:
    """A concrete run of local dates: `start` inclusive, `end` exclusive.

    `end` is None only for an unbounded (permanent) occurrence."""

    start: date
    end: date | None

    def contains(self, value: date) -> bool:
        return self.start <= value and (self.end is None or value < self.end)

    def intersect(self, other: Occurrence) -> Occurrence | None:
        start = max(self.start, other.start)
        ends = [end for end in (self.end, other.end) if end is not None]
        end = min(ends) if ends else None
        if end is not None and end <= start:
            return None
        return Occurrence(start, end)


@dataclass(frozen=True)
class AnnualRange:
    """A recurring range of month/days; wraps the year when end <= start."""

    start: MonthDay
    end: MonthDay

    def __post_init__(self) -> None:
        if self.start == self.end:
            raise ThemeWindowError("An annual window cannot start and end on the same day.")

    def occurrence_containing(self, value: date) -> Occurrence | None:
        start = (self.start.month, self.start.day)
        end = (self.end.month, self.end.day)
        today = MonthDay.of(value)
        year = value.year
        if start < end:
            if start <= today < end:
                return Occurrence(self.start.in_year(year), self.end.in_year(year))
            return None
        # Wraps the year end, e.g. 1 December -> 1 January.
        if today >= start:
            return Occurrence(self.start.in_year(year), self.end.in_year(year + 1))
        if today < end:
            return Occurrence(self.start.in_year(year - 1), self.end.in_year(year))
        return None

    def _offset(self, value: MonthDay) -> int:
        """Days from this range's start, in a non-leap reference year."""
        reference = 2025
        delta = (value.in_year(reference) - self.start.in_year(reference)).days
        return delta % 365

    @property
    def length(self) -> int:
        return self._offset(self.end) or 365

    def contains_range(self, other: AnnualRange) -> bool:
        start = self._offset(other.start)
        end = self._offset(other.end) or 365
        if end <= start:
            end += 365
        return start < self.length and end <= self.length


@dataclass(frozen=True)
class ThemeDefinition:
    key: ThemeKey
    name: str
    seasonal: bool
    # The approved range every availability window for this theme must lie
    # within. Mandatory for seasonal themes, so a seasonal selection always
    # has a finite end. None only for a non-seasonal theme.
    permitted: AnnualRange | None = None
    # Operator-facing description and registry version (bumped when the
    # theme's approved implementation changes). Display metadata only.
    description: str = ""
    version: int = 1

    def __post_init__(self) -> None:
        if self.seasonal and self.permitted is None:
            raise ValueError("A seasonal theme must declare its permitted range.")

    @property
    def protected(self) -> bool:
        """Classic (every non-seasonal theme) is permanent: it can never be
        disabled, scheduled or overridden."""
        return not self.seasonal

    @property
    def window_kinds(self) -> tuple[WindowKind, ...]:
        """The schedule kinds an operator may create for this theme. A
        seasonal theme is never permanent; a protected theme has none."""
        if not self.seasonal:
            return ()
        return (WindowKind.annual, WindowKind.single_day, WindowKind.one_off)


THEMES: dict[ThemeKey, ThemeDefinition] = {
    ThemeKey.classic: ThemeDefinition(
        ThemeKey.classic,
        "Classic MyKhaya",
        seasonal=False,
        description="The standard MyKhaya look. Permanent, on every plan.",
    ),
    ThemeKey.christmas: ThemeDefinition(
        ThemeKey.christmas,
        "Christmas",
        seasonal=True,
        # Owner decision: 1 December inclusive until 1 January exclusive.
        permitted=AnnualRange(MonthDay(12, 1), MonthDay(1, 1)),
        description="A festive touch for the Christmas season.",
    ),
}
DEFAULT_THEME = ThemeKey.classic
SEASONAL_THEMES = frozenset(key for key, value in THEMES.items() if value.seasonal)


@dataclass(frozen=True)
class AvailabilityWindow:
    kind: WindowKind
    start_month: int | None = None
    start_day: int | None = None
    end_month: int | None = None
    end_day: int | None = None
    start_date: date | None = None
    end_date: date | None = None

    def occurrence_containing(self, value: date) -> Occurrence | None:
        if self.kind == WindowKind.permanent:
            return Occurrence(date.min, None)
        if self.kind == WindowKind.annual:
            assert self.start_month and self.start_day and self.end_month and self.end_day
            return AnnualRange(
                MonthDay(self.start_month, self.start_day),
                MonthDay(self.end_month, self.end_day),
            ).occurrence_containing(value)
        if self.kind == WindowKind.single_day:
            assert self.start_date is not None
            day = Occurrence(self.start_date, self.start_date + timedelta(days=1))
            return day if day.contains(value) else None
        assert self.start_date is not None and self.end_date is not None
        span = Occurrence(self.start_date, self.end_date)
        return span if span.contains(value) else None


def validate_window(theme: ThemeKey, window: AvailabilityWindow) -> None:
    """Reject a window that is malformed for its kind, or that would make the
    theme available outside its registered permitted range. Used by every
    write path (and by the evaluator, which ignores invalid rows)."""
    definition = THEMES.get(theme)
    if definition is None or not definition.seasonal:
        raise ThemeWindowError("Only registered seasonal themes have availability windows.")
    annual_fields = (window.start_month, window.start_day, window.end_month, window.end_day)
    permitted = definition.permitted
    assert permitted is not None
    if window.kind == WindowKind.annual:
        if None in annual_fields or window.start_date or window.end_date:
            raise ThemeWindowError("An annual window needs a start and end month and day only.")
        assert window.start_month and window.start_day and window.end_month and window.end_day
        annual = AnnualRange(
            MonthDay(window.start_month, window.start_day),
            MonthDay(window.end_month, window.end_day),
        )
        if not permitted.contains_range(annual):
            raise ThemeWindowError("The window falls outside this theme's permitted dates.")
        return
    if any(value is not None for value in annual_fields):
        raise ThemeWindowError("Only annual windows use months and days.")
    if window.kind == WindowKind.permanent:
        if window.start_date or window.end_date:
            raise ThemeWindowError("A permanent window has no dates.")
        # A seasonal theme is never permanently available.
        raise ThemeWindowError("A seasonal theme cannot be available permanently.")
    if window.start_date is None:
        raise ThemeWindowError("This window needs a start date.")
    if window.kind == WindowKind.single_day:
        if window.end_date is not None:
            raise ThemeWindowError("A single-day window has no end date.")
        end = window.start_date + timedelta(days=1)
    else:
        if window.end_date is None or window.end_date <= window.start_date:
            raise ThemeWindowError("A one-off window must end after it starts.")
        end = window.end_date
    season = permitted.occurrence_containing(window.start_date)
    if season is None or season.end is None or end > season.end:
        raise ThemeWindowError("The window falls outside this theme's permitted dates.")


@dataclass(frozen=True)
class ThemeState:
    """A registered theme's platform configuration, as stored."""

    enabled: bool
    windows: tuple[AvailabilityWindow, ...] = ()
    selections_reset_at: datetime | None = None


@dataclass(frozen=True)
class PreferenceState:
    seasonal_themes_enabled: bool = False
    selected_theme: str | None = None
    selected_at: datetime | None = None
    selection_starts_on: date | None = None
    selection_ends_on: date | None = None
    # The Home whose entitlement authorised the selection: used only to tell a
    # genuine loss of entitlement there from merely viewing another Home.
    selection_home_id: uuid.UUID | None = None


# The commercial entitlement every seasonal theme requires (owner decision:
# Family and Ultimate). One key for all seasonal themes; Classic needs none.
SEASONAL_THEMES_ENTITLEMENT = "seasonal_themes.enabled"


@dataclass(frozen=True)
class EntitlementContext:
    """The commercial context of one evaluation: the active Home, whether the
    person holds SEASONAL_THEMES_ENTITLEMENT there, and the instant that
    entitlement is already known to end (a scheduled cancellation or a
    complimentary expiry), if any."""

    home_id: uuid.UUID | None = None
    entitled: bool = False
    entitled_until: datetime | None = None


NOT_ENTITLED = EntitlementContext()


def availability(theme: ThemeKey, state: ThemeState | None, today: date) -> Occurrence | None:
    """The occurrence of `theme` that contains `today`, or None.

    Classic is always available. A seasonal theme needs an enabled row and at
    least one valid window containing `today`; the result is clipped to the
    theme's permitted range as defence in depth against a bad stored row."""
    definition = THEMES.get(theme)
    if definition is None:
        return None
    if not definition.seasonal:
        return Occurrence(date.min, None)
    if state is None or not state.enabled:
        return None
    assert definition.permitted is not None
    season = definition.permitted.occurrence_containing(today)
    if season is None:
        return None
    found: list[Occurrence] = []
    for window in state.windows:
        try:
            validate_window(theme, window)
        except ThemeWindowError:
            continue
        occurrence = window.occurrence_containing(today)
        if occurrence is None:
            continue
        clipped = occurrence.intersect(season)
        if clipped is not None and clipped.contains(today):
            found.append(clipped)
    if not found:
        return None
    # Every candidate contains today, so their union is one contiguous run.
    end = max(item.end for item in found if item.end is not None)
    return Occurrence(min(item.start for item in found), end)


def next_available_from(theme: ThemeKey, state: ThemeState | None, today: date) -> date | None:
    """The first local date after `today` on which `theme` becomes available
    under its current configuration, or None (disabled, or nothing scheduled).

    Availability can only begin where a window occurrence begins, or where it
    is clipped by the start of the theme's permitted season, so only those
    dates are tested (a year ahead at most)."""
    definition = THEMES.get(theme)
    if definition is None or not definition.seasonal or state is None or not state.enabled:
        return None
    assert definition.permitted is not None
    horizon = today + timedelta(days=366)
    candidates: set[date] = set()
    for year in (today.year, today.year + 1):
        candidates.add(definition.permitted.start.in_year(year))
    for window in state.windows:
        try:
            validate_window(theme, window)
        except ThemeWindowError:
            continue
        if window.kind == WindowKind.annual:
            assert window.start_month and window.start_day
            for year in (today.year, today.year + 1):
                candidates.add(date(year, window.start_month, window.start_day))
        elif window.start_date is not None:
            candidates.add(window.start_date)
    for candidate in sorted(candidates):
        if today < candidate <= horizon and availability(theme, state, candidate) is not None:
            return candidate
    return None


class AvailabilityReason(StrEnum):
    """Why a theme can or cannot be chosen today, for one person in one Home.

    Precedence, first match wins: subscription_restricted (no entitlement in
    the active Home), theme_disabled (the per-theme platform switch is off),
    available, scheduled (a window opens on a later date), outside_window
    (enabled, but no window covers today or any later date).

    Two further states are deliberately not reasons here: the global
    `app_themes` switch being off makes the whole appearance API answer 404
    (ADR 0015), and whether a client build can draw a theme is known only to
    that client (its theme registry)."""

    available = "available"
    subscription_restricted = "subscription_restricted"
    theme_disabled = "theme_disabled"
    scheduled = "scheduled"
    outside_window = "outside_window"


def availability_reason(
    theme: ThemeKey,
    state: ThemeState | None,
    today: date,
    entitled: bool,
) -> tuple[AvailabilityReason, date | None]:
    """The authoritative reason for `theme` today, and the next local date it
    becomes available when that is known."""
    definition = THEMES.get(theme)
    if definition is None or not definition.seasonal:
        return AvailabilityReason.available, None
    available_today = availability(theme, state, today) is not None
    upcoming = None if available_today else next_available_from(theme, state, today)
    if not entitled:
        return AvailabilityReason.subscription_restricted, upcoming
    if state is None or not state.enabled:
        return AvailabilityReason.theme_disabled, None
    if available_today:
        return AvailabilityReason.available, None
    if upcoming is not None:
        return AvailabilityReason.scheduled, upcoming
    return AvailabilityReason.outside_window, None


def selection_is_valid(
    preference: PreferenceState,
    states: dict[ThemeKey, ThemeState],
    today: date,
    entitlement: EntitlementContext = NOT_ENTITLED,
) -> ThemeKey | None:
    """The selected seasonal theme if it should be in effect today, else None."""
    if not preference.seasonal_themes_enabled or preference.selected_theme is None:
        return None
    # The choice is personal and applies in whichever Home is active, but only
    # while the person is entitled *in that Home* right now. Entitlement is
    # resolved per (person, Home) and never spills from one Home into another
    # (docs/architecture/commercial-entitlements.md). An ineligible Home shows
    # Classic without clearing the choice (Owner decision, Phase 1 review).
    if not entitlement.entitled or entitlement.home_id is None:
        return None
    try:
        theme = ThemeKey(preference.selected_theme)
    except ValueError:
        return None
    if theme not in SEASONAL_THEMES:
        return None
    if preference.selection_starts_on is None or preference.selected_at is None:
        return None
    chosen = Occurrence(preference.selection_starts_on, preference.selection_ends_on)
    if not chosen.contains(today):
        # Expired (or not yet started): an earlier season's choice never
        # carries into a later one.
        return None
    state = states.get(theme)
    if availability(theme, state, today) is None:
        return None
    assert state is not None
    if state.selections_reset_at is not None and preference.selected_at <= (
        state.selections_reset_at
    ):
        return None
    return theme


def local_midnight(value: date, zone: ZoneInfo) -> datetime:
    """The first instant of local date `value`, in UTC.

    `fold=0` resolves an ambiguous or skipped local midnight to the earlier
    instant, so a boundary is never reported later than it really is."""
    return datetime.combine(value, time.min, tzinfo=zone).replace(fold=0).astimezone(UTC)


@dataclass(frozen=True)
class ThemeOption:
    key: ThemeKey
    name: str
    seasonal: bool
    available: bool
    available_until: datetime | None
    # A seasonal theme the person is not entitled to choose in this Home.
    locked: bool = False
    availability_reason: AvailabilityReason = AvailabilityReason.available
    # The next local date the theme becomes available, when not available
    # today and a later window is scheduled.
    available_from: date | None = None


@dataclass(frozen=True)
class Appearance:
    seasonal_themes_enabled: bool
    seasonal_themes_entitled: bool
    selected_theme: ThemeKey | None
    effective_theme: ThemeKey
    themes: tuple[ThemeOption, ...]
    evaluated_at: datetime
    valid_until: datetime
    timezone: str
    options: dict[ThemeKey, Occurrence | None] = field(default_factory=dict, repr=False)


def evaluate(
    preference: PreferenceState,
    states: dict[ThemeKey, ThemeState],
    now: datetime,
    zone: ZoneInfo,
    entitlement: EntitlementContext = NOT_ENTITLED,
) -> Appearance:
    """Pure evaluation of one person's appearance at `now` (aware UTC)."""
    today = now.astimezone(zone).date()
    selected = selection_is_valid(preference, states, today, entitlement)
    options: dict[ThemeKey, Occurrence | None] = {}
    rows: list[ThemeOption] = []
    for key, definition in THEMES.items():
        occurrence = availability(key, states.get(key), today)
        options[key] = occurrence
        reason, available_from = availability_reason(
            key, states.get(key), today, entitlement.entitled
        )
        rows.append(
            ThemeOption(
                key=key,
                name=definition.name,
                seasonal=definition.seasonal,
                available=occurrence is not None,
                available_until=(
                    local_midnight(occurrence.end, zone)
                    if occurrence is not None and occurrence.end is not None
                    else None
                ),
                locked=definition.seasonal and not entitlement.entitled,
                availability_reason=reason,
                available_from=available_from,
            )
        )
    # Availability and selections only change at a local midnight, when a
    # known entitlement end passes, or when platform configuration or the
    # subscription changes (bounded by MAX_EVALUATION_TTL).
    bounds = [local_midnight(today + timedelta(days=1), zone), now + MAX_EVALUATION_TTL]
    if entitlement.entitled and entitlement.entitled_until is not None:
        bounds.append(max(entitlement.entitled_until, now))
    valid_until = min(bounds)
    return Appearance(
        seasonal_themes_enabled=preference.seasonal_themes_enabled,
        seasonal_themes_entitled=entitlement.entitled,
        selected_theme=selected,
        effective_theme=selected or DEFAULT_THEME,
        themes=tuple(rows),
        evaluated_at=now,
        valid_until=valid_until,
        timezone=zone.key,
        options=options,
    )


def apply_change(
    current: PreferenceState,
    appearance: Appearance,
    now: datetime,
    *,
    seasonal_themes_enabled: bool | None,
    selected_theme: ThemeKey | None,
    selected_theme_given: bool,
    entitlement: EntitlementContext = NOT_ENTITLED,
) -> PreferenceState:
    """The deterministic preference state machine for one update.

    * Turning seasonal themes on, or choosing a seasonal theme, requires the
      seasonal-themes entitlement in the active Home. Turning them off and
      restoring Classic never do.

    * Turning seasonal themes off always clears the selection, so turning
      them back on later never revives an old choice.
    * Turning them on never selects anything by itself.
    * Selecting Classic (or null) clears the selection.
    * Selecting a seasonal theme requires seasonal themes to be on (now or in
      this same request) and the theme to be available today; the selection
      records the current occurrence so it expires with it.
    """
    enabled = current.seasonal_themes_enabled
    if seasonal_themes_enabled is not None:
        enabled = seasonal_themes_enabled
    selection = current
    if seasonal_themes_enabled is False:
        if selected_theme_given and selected_theme not in (None, ThemeKey.classic):
            raise ThemeSelectionError(
                "seasonal_themes_disabled",
                "Turn on seasonal themes to choose a seasonal theme.",
            )
        return PreferenceState(seasonal_themes_enabled=False)
    if seasonal_themes_enabled is True and not entitlement.entitled:
        raise ThemeSelectionError(
            "not_entitled", "Seasonal themes are included with MyKhaya Family and Ultimate."
        )
    if not selected_theme_given:
        return PreferenceState(
            seasonal_themes_enabled=enabled,
            selected_theme=selection.selected_theme,
            selected_at=selection.selected_at,
            selection_starts_on=selection.selection_starts_on,
            selection_ends_on=selection.selection_ends_on,
            selection_home_id=selection.selection_home_id,
        )
    if selected_theme in (None, ThemeKey.classic):
        return PreferenceState(seasonal_themes_enabled=enabled)
    assert selected_theme is not None
    if selected_theme not in SEASONAL_THEMES:
        raise ThemeSelectionError("theme_unknown", "That theme is not available.")
    if not entitlement.entitled or entitlement.home_id is None:
        raise ThemeSelectionError(
            "not_entitled", "Seasonal themes are included with MyKhaya Family and Ultimate."
        )
    if not enabled:
        raise ThemeSelectionError(
            "seasonal_themes_disabled",
            "Turn on seasonal themes to choose a seasonal theme.",
        )
    occurrence = appearance.options.get(selected_theme)
    if occurrence is None:
        raise ThemeSelectionError("theme_unavailable", "That theme is not available right now.")
    return PreferenceState(
        seasonal_themes_enabled=True,
        selected_theme=selected_theme.value,
        selected_at=now,
        selection_starts_on=occurrence.start,
        selection_ends_on=occurrence.end,
        selection_home_id=entitlement.home_id,
    )


async def load_theme_states(db: AsyncSession) -> dict[ThemeKey, ThemeState]:
    """Read every registered seasonal theme's configuration (two small tables).

    Rows for keys that are not in the code registry are ignored."""
    themes = (await db.scalars(select(PlatformTheme))).all()
    windows = (await db.scalars(select(PlatformThemeWindow))).all()
    by_theme: dict[str, list[AvailabilityWindow]] = {}
    for row in windows:
        try:
            kind = WindowKind(row.kind)
        except ValueError:
            continue
        by_theme.setdefault(row.theme_key, []).append(
            AvailabilityWindow(
                kind=kind,
                start_month=row.start_month,
                start_day=row.start_day,
                end_month=row.end_month,
                end_day=row.end_day,
                start_date=row.start_date,
                end_date=row.end_date,
            )
        )
    states: dict[ThemeKey, ThemeState] = {}
    for theme in themes:
        try:
            key = ThemeKey(theme.theme_key)
        except ValueError:
            continue
        if key not in SEASONAL_THEMES:
            continue
        states[key] = ThemeState(
            enabled=bool(theme.enabled),
            windows=tuple(by_theme.get(theme.theme_key, ())),
            selections_reset_at=theme.selections_reset_at,
        )
    return states


def _preference_state(row: UserThemePreference | None) -> PreferenceState:
    if row is None:
        return PreferenceState()
    return PreferenceState(
        seasonal_themes_enabled=bool(row.seasonal_themes_enabled),
        selected_theme=row.selected_theme,
        selected_at=row.selected_at,
        selection_starts_on=row.selection_starts_on,
        selection_ends_on=row.selection_ends_on,
        selection_home_id=row.selection_home_id,
    )


async def entitlement_context(
    db: AsyncSession, user_id: uuid.UUID, home_id: uuid.UUID | None
) -> EntitlementContext:
    """Resolve the seasonal-themes entitlement through the central service.

    No parallel plan logic: `explain_user_entitlement` decides (own Home,
    legacy member or explicit Family sponsorship; trials, grace periods,
    complimentary and Founding Beta access all flow through its effective-plan
    resolution). A Home the person is not an active member of resolves to
    not entitled, exactly like a Free Home, so nothing is disclosed."""
    if home_id is None:
        return NOT_ENTITLED
    # Imported here: mykhaya.entitlements imports mykhaya.schemas, which
    # imports this module.
    from mykhaya.entitlements import (
        explain_user_entitlement,
        get_home_subscription,
        known_entitlement_end,
    )

    decision = await explain_user_entitlement(db, user_id, home_id, SEASONAL_THEMES_ENTITLEMENT)
    if decision is None:
        return EntitlementContext(home_id=home_id, entitled=False)
    subscription = await get_home_subscription(db, decision.home_id)
    return EntitlementContext(
        home_id=home_id,
        entitled=True,
        entitled_until=known_entitlement_end(subscription),
    )


def _clear_selection(row: UserThemePreference) -> None:
    row.selected_theme = None
    row.selected_at = None
    row.selection_starts_on = None
    row.selection_ends_on = None
    row.selection_home_id = None


async def appearance_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    zone: ZoneInfo,
    home_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> Appearance:
    """Evaluate one person's appearance in the context of `home_id`.

    Viewing an ineligible Home only shows Classic; it never clears the
    choice. A genuine loss is different: when the Home that authorised the
    selection (`selection_home_id`) no longer entitles the person, the
    selection is cleared (the caller commits), so a later upgrade does not
    revive it. Accepted limitation (Owner decision): if the entitlement is
    lost and regained with no evaluation in that Home in between, the choice
    can apply again within the same season."""
    entitlement = await entitlement_context(db, user_id, home_id)
    row = await db.scalar(select(UserThemePreference).where(UserThemePreference.user_id == user_id))
    if (
        row is not None
        and row.selected_theme is not None
        and home_id is not None
        and row.selection_home_id == home_id
        and not entitlement.entitled
    ):
        _clear_selection(row)
        await db.flush()
    return evaluate(
        _preference_state(row), await load_theme_states(db), now or utc_now(), zone, entitlement
    )


async def update_user_preferences(
    db: AsyncSession,
    user_id: uuid.UUID,
    zone: ZoneInfo,
    *,
    seasonal_themes_enabled: bool | None,
    selected_theme: ThemeKey | None,
    selected_theme_given: bool,
    home_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> Appearance:
    """Apply one change for `user_id` only, in the context of `home_id`.
    The caller commits."""
    moment = now or utc_now()
    entitlement = await entitlement_context(db, user_id, home_id)
    # Create the row if needed without racing a concurrent first write, then
    # lock it so two concurrent updates apply one after the other.
    await db.execute(
        insert(UserThemePreference)
        .values(user_id=user_id)
        .on_conflict_do_nothing(index_elements=[UserThemePreference.user_id])
    )
    row = await db.scalar(
        select(UserThemePreference).where(UserThemePreference.user_id == user_id).with_for_update()
    )
    assert row is not None
    # Share-lock the platform theme rows before reading them. Every PCC
    # change locks its theme row exclusively, so a selection and a disable
    # (or schedule change) never interleave: either this update sees the
    # change, or the change waits for this update and its selection reset
    # covers the selection written here.
    await db.execute(select(PlatformTheme.id).with_for_update(read=True))
    states = await load_theme_states(db)
    if (
        row.selected_theme is not None
        and home_id is not None
        and row.selection_home_id == home_id
        and not entitlement.entitled
    ):
        _clear_selection(row)
    current = _preference_state(row)
    before = evaluate(current, states, moment, zone, entitlement)
    updated = apply_change(
        current,
        before,
        moment,
        seasonal_themes_enabled=seasonal_themes_enabled,
        selected_theme=selected_theme,
        selected_theme_given=selected_theme_given,
        entitlement=entitlement,
    )
    if updated.selected_theme is not None and updated.selected_at is not None:
        reset_at = states[ThemeKey(updated.selected_theme)].selections_reset_at
        if reset_at is not None and updated.selected_at <= reset_at:
            # A selection made now, while the theme is available, must count
            # as after the last reset even if this process's clock is behind
            # the one that recorded it.
            updated = replace(updated, selected_at=reset_at + timedelta(microseconds=1))
    row.seasonal_themes_enabled = updated.seasonal_themes_enabled
    row.selected_theme = updated.selected_theme
    row.selected_at = updated.selected_at
    row.selection_starts_on = updated.selection_starts_on
    row.selection_ends_on = updated.selection_ends_on
    row.selection_home_id = updated.selection_home_id
    await db.flush()
    return evaluate(updated, states, moment, zone, entitlement)


async def clear_user_theme_preferences(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Remove a person's theme preferences (anonymisation). The caller commits."""
    await db.execute(delete(UserThemePreference).where(UserThemePreference.user_id == user_id))
