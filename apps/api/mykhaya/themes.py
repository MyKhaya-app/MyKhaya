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
* seasonal themes are not on for the person: their own switch, or where
  they never set it, the global seasonal themes enablement policy, or PCC's
  one-time enablement action over an earlier switch-off
  (effective_preference). Seasonal-only: none of this governs Classic;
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

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya.ids import uuid7
from mykhaya.models import (
    PlatformSetting,
    PlatformTheme,
    PlatformThemeWindow,
    UserSeasonalEnablementGrant,
    UserSeasonalThemeState,
    UserSeasonalWelcomeAcknowledgement,
    UserThemePreference,
)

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


class ActivationMode(StrEnum):
    """How eligible people get a seasonal theme (ADR 0015 amendment).

    manual: each person chooses it (the default, and the only mode before
    2026-12-07). invite: a one-off welcome invites them to choose it.
    automatic: it applies without a stored choice until they return to
    Classic. Invite and automatic hold only for the seasonal occurrence PCC
    authorised them for; every other occurrence is manual."""

    manual = "manual"
    invite = "invite"
    automatic = "automatic"


class ActivationSource(StrEnum):
    """Why a seasonal theme is in effect: the person's own stored choice, or
    automatic activation (which stores nothing)."""

    selection = "selection"
    automatic = "automatic"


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
    # The PCC-editable wording (mykhaya.notifications.default_templates) for
    # this theme's seasonal welcome sheet, or None for no welcome. Rendered
    # only, never delivered: the welcome is part of the theme, not a
    # notification.
    welcome_template: str | None = None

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
        welcome_template="theme.christmas.welcome",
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
    activation_mode: ActivationMode = ActivationMode.manual
    # The first day of the season invite/automatic was authorised for.
    activation_season_starts_on: date | None = None
    welcome_enabled: bool = False
    # The welcome announcement revision and the occurrence it belongs to
    # (current_welcome_revision); 0 is the original welcome.
    welcome_revision: int = 0
    welcome_revision_season_starts_on: date | None = None


def current_welcome_revision(state: ThemeState | None, season: date) -> int:
    """The welcome announcement revision in force for `season`.

    A revision belongs to one seasonal occurrence: one stored for another
    occurrence (last year's reissue) counts as 0, the original welcome, so
    each season starts afresh without anything running at its end."""
    if state is None or state.welcome_revision_season_starts_on != season:
        return 0
    return max(state.welcome_revision, 0)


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
    # When the person last set seasonal_themes_enabled themselves (None:
    # never). Not changed by apply_change; the caller stamps it.
    seasonal_themes_changed_at: datetime | None = None

    @property
    def explicitly_off(self) -> bool:
        """The person switched seasonal themes off themselves. Automatic
        activation and seasonal welcomes always respect this, unless PCC's
        one-time enablement action has overridden a switch-off made before
        it (see effective_preference, which then reports the switch on)."""
        return not self.seasonal_themes_enabled and self.seasonal_themes_changed_at is not None


# --- Seasonal themes enablement (ADR 0015 amendment, Owner 2026-12-08) ---------------
#
# These apply to seasonal themes only. The personal switch they resolve
# (`seasonal_themes_enabled`) has never governed Classic, and must not be
# reused for any future non-seasonal ("standard") theme.

# The platform_settings key holding the global policy. Written only by the
# dedicated PCC routes (mykhaya.theme_admin); it is deliberately absent from
# the generic settings schema, so PUT /platform/settings/{key} refuses it.
SEASONAL_ENABLEMENT_SETTING_KEY = "seasonal_themes_enablement"


class SeasonalEnablementMode(StrEnum):
    """The global seasonal themes enablement policy.

    user_controlled: each person's own switch decides; never set means off
    (the behaviour before 2026-12-08, and the policy when nothing is stored).
    enabled_by_default: never set means on, wherever the person is entitled
    in the active Home."""

    user_controlled = "user_controlled"
    enabled_by_default = "enabled_by_default"


class SeasonalSwitchSource(StrEnum):
    """Why the effective seasonal themes switch has its value."""

    # The person set it themselves (stored, with seasonal_themes_changed_at),
    # or chose a seasonal theme, which stores it on.
    user = "user"
    # The person never set it: the platform policy decides (off under User
    # controlled, unless automatic activation is showing a theme to them).
    platform_default = "platform_default"
    # PCC's one-time enablement action overrides their earlier switch-off.
    administrative_enablement = "administrative_enablement"


@dataclass(frozen=True)
class SeasonalEnablementPolicy:
    mode: SeasonalEnablementMode = SeasonalEnablementMode.user_controlled
    # The current "Enable for all eligible users" action, if any. It exists
    # only under enabled_by_default: returning to User controlled clears it,
    # and choosing Enabled by default again never brings it back.
    action_id: uuid.UUID | None = None
    action_at: datetime | None = None
    action_grants: int | None = None

    @property
    def has_action(self) -> bool:
        return (
            self.mode == SeasonalEnablementMode.enabled_by_default
            and self.action_id is not None
            and self.action_at is not None
        )


USER_CONTROLLED = SeasonalEnablementPolicy()


def parse_enablement_policy(value: object) -> SeasonalEnablementPolicy:
    """Read a stored policy, failing closed: anything missing, unknown or
    malformed is User controlled with no action (the pre-2026-12-08
    behaviour), and a malformed action is no action."""
    if not isinstance(value, dict):
        return USER_CONTROLLED
    try:
        mode = SeasonalEnablementMode(str(value.get("mode")))
    except ValueError:
        return USER_CONTROLLED
    if mode != SeasonalEnablementMode.enabled_by_default:
        return USER_CONTROLLED
    action_id: uuid.UUID | None = None
    action_at: datetime | None = None
    action_grants: int | None = None
    try:
        if value.get("action_id") is not None and value.get("action_at") is not None:
            action_id = uuid.UUID(str(value["action_id"]))
            action_at = datetime.fromisoformat(str(value["action_at"]))
            if action_at.tzinfo is None:
                raise ValueError("naive action timestamp")
            grants = value.get("action_grants")
            action_grants = grants if isinstance(grants, int) else None
    except (TypeError, ValueError):
        action_id, action_at, action_grants = None, None, None
    return SeasonalEnablementPolicy(mode, action_id, action_at, action_grants)


def grant_may_apply(preference: PreferenceState, policy: SeasonalEnablementPolicy) -> bool:
    """Whether the current action could override this person's stored state:
    a switch-off they made themselves at or before the action. A decision
    made after it (or never made) is never overridden, so the grant lookup
    is skipped for everyone else."""
    return (
        policy.has_action
        and policy.action_at is not None
        and preference.explicitly_off
        and preference.seasonal_themes_changed_at is not None
        and preference.seasonal_themes_changed_at <= policy.action_at
    )


def effective_preference(
    stored: PreferenceState,
    policy: SeasonalEnablementPolicy,
    granted_action: uuid.UUID | None,
    entitled: bool,
) -> tuple[PreferenceState, SeasonalSwitchSource]:
    """The person's effective seasonal themes switch, without storing it.

    First match wins:

    1. Stored on: on (the person's own decision, or a stored selection).
    2. Switched off by the person: off, unless the current one-time
       enablement action included them (`granted_action` is that action),
       the switch-off was at or before the action, and they are entitled in
       the active Home; then on.
    3. Never set: on under Enabled by default where they are entitled in the
       active Home; otherwise off.

    Policy-derived values apply only where the person is entitled, so an
    ineligible Home looks exactly as it always has, and nothing here can
    confer the entitlement itself. The stored row is never changed."""
    if stored.seasonal_themes_enabled:
        return stored, SeasonalSwitchSource.user
    if stored.seasonal_themes_changed_at is not None:
        if (
            entitled
            and granted_action is not None
            and granted_action == policy.action_id
            and grant_may_apply(stored, policy)
        ):
            return (
                replace(stored, seasonal_themes_enabled=True),
                SeasonalSwitchSource.administrative_enablement,
            )
        return stored, SeasonalSwitchSource.user
    if entitled and policy.mode == SeasonalEnablementMode.enabled_by_default:
        return replace(stored, seasonal_themes_enabled=True), SeasonalSwitchSource.platform_default
    return stored, SeasonalSwitchSource.platform_default


@dataclass(frozen=True)
class SeasonalState:
    """One person's own decisions for one theme in one season."""

    opted_out_at: datetime | None = None
    # Acknowledged the original welcome (revision 0).
    welcomed_at: datetime | None = None
    # Reissued welcome revisions (1 and later) acknowledged this season.
    acknowledged_revisions: frozenset[int] = frozenset()


# Keyed by (theme, first day of its season).
SeasonalStates = dict[tuple["ThemeKey", date], SeasonalState]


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


def season_of(theme: ThemeKey, today: date) -> date | None:
    """The first day of `theme`'s seasonal occurrence (its permitted range)
    containing `today`, or None out of season. This identifies "a season":
    activation authorisations, opt-outs and welcomes are all scoped to it, so
    a new year is always a new season, whatever the windows inside it."""
    definition = THEMES.get(theme)
    if definition is None or definition.permitted is None:
        return None
    occurrence = definition.permitted.occurrence_containing(today)
    return occurrence.start if occurrence is not None else None


def next_season_of(theme: ThemeKey, today: date) -> date | None:
    """The season containing `today`, else the next one to start."""
    current = season_of(theme, today)
    if current is not None:
        return current
    definition = THEMES.get(theme)
    if definition is None or definition.permitted is None:
        return None
    start = definition.permitted.start.in_year(today.year)
    return start if start > today else definition.permitted.start.in_year(today.year + 1)


def effective_activation_mode(
    theme: ThemeKey, state: ThemeState | None, today: date
) -> ActivationMode:
    """The activation mode in force for `theme` today. Invite and automatic
    hold only within the season PCC authorised them for; anything else
    (another season, or no authorisation) is Manual. Worked out on every
    evaluation, so an authorisation lapses at its season's end even if
    nothing ran at that moment, and never carries into a later year."""
    if state is None or state.activation_mode == ActivationMode.manual:
        return ActivationMode.manual
    season = season_of(theme, today)
    if season is None or state.activation_season_starts_on != season:
        return ActivationMode.manual
    return state.activation_mode


@dataclass(frozen=True)
class WelcomeOffer:
    """A seasonal welcome the person has not yet acknowledged this season."""

    theme: ThemeKey
    season_starts_on: date
    mode: ActivationMode
    # The announcement revision offered (0: the original welcome).
    revision: int = 0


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
    # Why the effective seasonal theme applies (None for Classic).
    activation: ActivationSource | None = None
    # The seasonal welcome to show now, if any.
    welcome: WelcomeOffer | None = None
    # Why seasonal_themes_enabled (the effective switch) has its value.
    seasonal_themes_source: SeasonalSwitchSource = SeasonalSwitchSource.user


def evaluate(
    preference: PreferenceState,
    states: dict[ThemeKey, ThemeState],
    now: datetime,
    zone: ZoneInfo,
    entitlement: EntitlementContext = NOT_ENTITLED,
    seasonal: SeasonalStates | None = None,
    source: SeasonalSwitchSource | None = None,
    welcome_revisions: bool = False,
) -> Appearance:
    """Pure evaluation of one person's appearance at `now` (aware UTC).

    `preference` is the effective preference (effective_preference) and
    `source` why its switch has its value; without one, the switch is the
    person's own when they set it or chose a theme, else the platform
    default. The switch reported is the effective one: it also reads on for
    a person who never set it while automatic activation is showing them a
    seasonal theme, so the app never says "off" over a theme that is on.

    Precedence, after the gates every seasonal theme already had (global
    switch, entitlement in the active Home, platform switch, availability
    window, all applied by selection_is_valid/availability):

    1. A valid explicit selection applies (unchanged).
    2. Otherwise nothing seasonal applies if the person switched seasonal
       themes off themselves, or returned to Classic in this season.
    3. Otherwise a theme under automatic activation for this season applies,
       without storing a selection (first in registry order).
    4. Otherwise Classic.

    The welcome (one per evaluation): under Automatic with the welcome on,
    to anyone the theme is showing for, whether by automatic activation or
    their own valid selection, who has not opted out of or acknowledged it
    this season; under Invite, to anyone who has not chosen the theme and
    has not acknowledged it.

    Reissued welcomes (`welcome_revisions`: the client declared it can
    acknowledge a revision): when PCC has reissued the welcome this season,
    the offer is the current revision, to anyone the rules above select who
    has not acknowledged that revision, whatever they did with earlier ones.
    Without the declaration (an older client), only the original welcome is
    ever offered, exactly as before reissues existed: it could not
    acknowledge a later revision, so it would offer it again and again."""
    seasonal = seasonal or {}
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
    eligible = (
        entitlement.entitled and entitlement.home_id is not None and not preference.explicitly_off
    )
    automatic: ThemeKey | None = None
    welcome: WelcomeOffer | None = None
    for key in THEMES:
        if key not in SEASONAL_THEMES or not eligible or options.get(key) is None:
            continue
        season = season_of(key, today)
        if season is None:
            continue
        mode = effective_activation_mode(key, states.get(key), today)
        decided = seasonal.get((key, season), SeasonalState())
        if (
            selected is None
            and automatic is None
            and mode == ActivationMode.automatic
            and decided.opted_out_at is None
        ):
            automatic = key
        if welcome is not None or THEMES[key].welcome_template is None:
            continue
        state = states.get(key)
        revision = current_welcome_revision(state, season) if welcome_revisions else 0
        if revision > 0:
            if revision in decided.acknowledged_revisions:
                continue
        elif decided.welcomed_at is not None:
            continue
        # Automatic: offered to everyone it is showing for, however it
        # shows (automatic activation, or their own valid selection; Owner
        # clarification 2026-12-08), unless they opted out this season.
        if (
            mode == ActivationMode.automatic
            and (automatic == key or selected == key)
            and decided.opted_out_at is None
            and state
            and state.welcome_enabled
        ):
            welcome = WelcomeOffer(key, season, mode, revision)
        elif mode == ActivationMode.invite and selected != key:
            welcome = WelcomeOffer(key, season, mode, revision)
    effective = selected or automatic or DEFAULT_THEME
    activation = (
        ActivationSource.selection
        if selected is not None
        else ActivationSource.automatic
        if automatic is not None
        else None
    )
    # Availability and selections only change at a local midnight, when a
    # known entitlement end passes, or when platform configuration or the
    # subscription changes (bounded by MAX_EVALUATION_TTL).
    bounds = [local_midnight(today + timedelta(days=1), zone), now + MAX_EVALUATION_TTL]
    if entitlement.entitled and entitlement.entitled_until is not None:
        bounds.append(max(entitlement.entitled_until, now))
    valid_until = min(bounds)
    if source is None:
        source = (
            SeasonalSwitchSource.user
            if preference.seasonal_themes_enabled or preference.seasonal_themes_changed_at
            else SeasonalSwitchSource.platform_default
        )
    switch_on = preference.seasonal_themes_enabled or (
        source == SeasonalSwitchSource.platform_default and automatic is not None
    )
    return Appearance(
        seasonal_themes_enabled=switch_on,
        seasonal_themes_source=source,
        seasonal_themes_entitled=entitlement.entitled,
        selected_theme=selected,
        effective_theme=effective,
        themes=tuple(rows),
        evaluated_at=now,
        valid_until=valid_until,
        timezone=zone.key,
        options=options,
        activation=activation,
        welcome=welcome,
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
        try:
            mode = ActivationMode(theme.activation_mode or ActivationMode.manual)
        except ValueError:
            mode = ActivationMode.manual
        states[key] = ThemeState(
            enabled=bool(theme.enabled),
            windows=tuple(by_theme.get(theme.theme_key, ())),
            selections_reset_at=theme.selections_reset_at,
            activation_mode=mode,
            activation_season_starts_on=theme.activation_season_starts_on,
            welcome_enabled=bool(theme.welcome_enabled),
            welcome_revision=int(theme.welcome_revision or 0),
            welcome_revision_season_starts_on=theme.welcome_revision_season_starts_on,
        )
    return states


async def load_seasonal_states(db: AsyncSession, user_id: uuid.UUID) -> SeasonalStates:
    """The person's own per-season decisions (a handful of rows at most)."""
    rows = (
        await db.scalars(
            select(UserSeasonalThemeState).where(UserSeasonalThemeState.user_id == user_id)
        )
    ).all()
    found: SeasonalStates = {}
    for row in rows:
        try:
            key = ThemeKey(row.theme_key)
        except ValueError:
            continue
        found[(key, row.season_starts_on)] = SeasonalState(row.opted_out_at, row.welcomed_at)
    acknowledgements = (
        await db.execute(
            select(
                UserSeasonalWelcomeAcknowledgement.theme_key,
                UserSeasonalWelcomeAcknowledgement.season_starts_on,
                UserSeasonalWelcomeAcknowledgement.revision,
            ).where(UserSeasonalWelcomeAcknowledgement.user_id == user_id)
        )
    ).all()
    revisions: dict[tuple[ThemeKey, date], set[int]] = {}
    for theme_key, season_starts_on, revision in acknowledgements:
        try:
            key = ThemeKey(theme_key)
        except ValueError:
            continue
        revisions.setdefault((key, season_starts_on), set()).add(revision)
    for identity, acknowledged in revisions.items():
        found[identity] = replace(
            found.get(identity, SeasonalState()), acknowledged_revisions=frozenset(acknowledged)
        )
    return found


async def record_welcome_acknowledgement(
    db: AsyncSession,
    user_id: uuid.UUID,
    theme: ThemeKey,
    season: date,
    revision: int,
    at: datetime,
) -> None:
    """Record that the person acknowledged exactly this announcement:
    theme, seasonal occurrence and revision. Revision 0 is the original
    welcome (welcomed_at, first instant kept); later revisions are add-only
    rows, one atomic insert that ignores a repeat (two devices together, a
    retried request). An acknowledgement never stands for any other season
    or revision. The caller commits."""
    if revision == 0:
        await record_seasonal_decision(db, user_id, theme, season, welcomed_at=at)
        return
    await db.execute(
        insert(UserSeasonalWelcomeAcknowledgement)
        .values(
            id=uuid7(),
            user_id=user_id,
            theme_key=theme.value,
            season_starts_on=season,
            revision=revision,
            acknowledged_at=at,
        )
        .on_conflict_do_nothing(constraint="uq_user_seasonal_welcome_acknowledgement")
    )


async def record_seasonal_decision(
    db: AsyncSession,
    user_id: uuid.UUID,
    theme: ThemeKey,
    season: date,
    *,
    opted_out_at: datetime | None = None,
    welcomed_at: datetime | None = None,
) -> None:
    """Record an opt-out and/or welcome acknowledgement, idempotently.

    One atomic upsert on (person, theme, season): concurrent requests (two
    devices acknowledging together) cannot conflict, and the first recorded
    instant of each decision is kept. Never touches another theme or
    season. The caller commits."""
    statement = insert(UserSeasonalThemeState).values(
        id=uuid7(),
        user_id=user_id,
        theme_key=theme.value,
        season_starts_on=season,
        opted_out_at=opted_out_at,
        welcomed_at=welcomed_at,
    )
    table = UserSeasonalThemeState.__table__
    await db.execute(
        statement.on_conflict_do_update(
            constraint="uq_user_seasonal_theme_state",
            set_={
                "opted_out_at": func.coalesce(
                    table.c.opted_out_at, statement.excluded.opted_out_at
                ),
                "welcomed_at": func.coalesce(table.c.welcomed_at, statement.excluded.welcomed_at),
                "updated_at": func.now(),
            },
        )
    )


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
        seasonal_themes_changed_at=row.seasonal_themes_changed_at,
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


async def load_enablement_policy(db: AsyncSession) -> SeasonalEnablementPolicy:
    """The global seasonal themes enablement policy (one indexed read by
    unique key). No row, or an unreadable one, is User controlled."""
    value = await db.scalar(
        select(PlatformSetting.value).where(PlatformSetting.key == SEASONAL_ENABLEMENT_SETTING_KEY)
    )
    return parse_enablement_policy(value)


async def granted_action(
    db: AsyncSession,
    user_id: uuid.UUID,
    preference: PreferenceState,
    policy: SeasonalEnablementPolicy,
) -> uuid.UUID | None:
    """The enablement action this person's grant belongs to, if it could
    matter (grant_may_apply). One lookup by the unique user index, and only
    for a person whose own switch-off predates the current action; never a
    scan of the grant population."""
    if not grant_may_apply(preference, policy):
        return None
    return await db.scalar(
        select(UserSeasonalEnablementGrant.action_id).where(
            UserSeasonalEnablementGrant.user_id == user_id
        )
    )


async def _effective(
    db: AsyncSession,
    user_id: uuid.UUID,
    stored: PreferenceState,
    policy: SeasonalEnablementPolicy,
    entitlement: EntitlementContext,
) -> tuple[PreferenceState, SeasonalSwitchSource]:
    grant = await granted_action(db, user_id, stored, policy)
    return effective_preference(stored, policy, grant, entitlement.entitled)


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
    welcome_revisions: bool = False,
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
    # The effective switch is worked out here and never written back.
    effective, source = await _effective(
        db, user_id, _preference_state(row), await load_enablement_policy(db), entitlement
    )
    return evaluate(
        effective,
        await load_theme_states(db),
        now or utc_now(),
        zone,
        entitlement,
        await load_seasonal_states(db, user_id),
        source,
        welcome_revisions,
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
    welcome_acknowledged: ThemeKey | None = None,
    welcome_season_starts_on: date | None = None,
    welcome_revision: int | None = None,
    welcome_revisions: bool = False,
) -> Appearance:
    """Apply one change for `user_id` only, in the context of `home_id`.
    The caller commits.

    Besides the existing preference state machine (apply_change):

    * setting seasonal_themes_enabled stamps seasonal_themes_changed_at, so
      an explicit "off" is told apart from never having set it;
    * returning to Classic while a theme is under automatic activation for
      this season records an opt-out for that theme and season only;
    * welcome_acknowledged records that the person has seen that theme's
      welcome this season (idempotent). With welcome_season_starts_on and
      welcome_revision it names the exact announcement presented: another
      season's is refused, as is a revision not yet issued; an earlier
      revision is recorded as itself and never as the current one. Without
      a revision (older clients) it is the original welcome, revision 0."""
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
    # Read the enablement policy only now, with this person's row locked.
    # PCC's enablement action share-locks the rows it considers, so either
    # this update committed before the action read this row (and is part of
    # the history the action may override), or it reads the action here and
    # stamps its decision after it (below), so the action never overrides it.
    policy = await load_enablement_policy(db)
    stored = _preference_state(row)
    effective, source = await _effective(db, user_id, stored, policy, entitlement)
    seasonal = await load_seasonal_states(db, user_id)
    before = evaluate(
        effective, states, moment, zone, entitlement, seasonal, source, welcome_revisions
    )
    # The state machine works from the switch as the person sees it.
    current = replace(effective, seasonal_themes_enabled=before.seasonal_themes_enabled)
    today = moment.astimezone(zone).date()
    acknowledged_season: date | None = None
    if welcome_acknowledged is not None:
        acknowledged_season = season_of(welcome_acknowledged, today)
        if welcome_acknowledged not in SEASONAL_THEMES or acknowledged_season is None:
            raise ThemeSelectionError("theme_unavailable", "That theme is not in season.")
        if welcome_season_starts_on is not None and welcome_season_starts_on != acknowledged_season:
            raise ThemeSelectionError(
                "welcome_stale", "That welcome belongs to another season. Reload and try again."
            )
        # Read under the share lock on the theme rows above, so a concurrent
        # reissue is either already visible here or waits for this request.
        issued = current_welcome_revision(states.get(welcome_acknowledged), acknowledged_season)
        if welcome_revision is not None and welcome_revision > issued:
            raise ThemeSelectionError(
                "welcome_stale", "That welcome is not current. Reload and try again."
            )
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
    # Store only what the person did. An effective value (platform default,
    # enablement action, automatic activation) is never written back:
    # * the switch, stamped, when they set it;
    # * on, stamped, when choosing a seasonal theme turns a stored "off" into
    #   "on" (a stored selection requires it:
    #   ck_user_theme_selection_requires_seasonal). That is the person's own
    #   decision, so it is recorded as one and survives any later policy
    #   change; a choice made with the switch already stored on changes
    #   nothing about the switch;
    # * otherwise unchanged (reading, acknowledging a welcome, Classic).
    # The stamp is the server's clock, ordered strictly after the current
    # enablement action (read under this row's lock) even if this process's
    # clock is behind the one that recorded it.
    stamped = moment
    if policy.action_at is not None and stamped <= policy.action_at:
        stamped = policy.action_at + timedelta(microseconds=1)
    changed_at: datetime | None
    if seasonal_themes_enabled is not None:
        stored_enabled = updated.seasonal_themes_enabled
        changed_at = stamped
    elif updated.selected_theme is not None:
        stored_enabled = True
        changed_at = row.seasonal_themes_changed_at if row.seasonal_themes_enabled else stamped
    else:
        stored_enabled = bool(row.seasonal_themes_enabled)
        changed_at = row.seasonal_themes_changed_at
    updated = replace(
        updated, seasonal_themes_enabled=stored_enabled, seasonal_themes_changed_at=changed_at
    )
    row.seasonal_themes_enabled = stored_enabled
    row.selected_theme = updated.selected_theme
    row.selected_at = updated.selected_at
    row.selection_starts_on = updated.selection_starts_on
    row.selection_ends_on = updated.selection_ends_on
    row.selection_home_id = updated.selection_home_id
    row.seasonal_themes_changed_at = changed_at
    if selected_theme_given and selected_theme in (None, ThemeKey.classic) and entitlement.entitled:
        # Returning to Classic during automatic activation is an opt-out for
        # the rest of that season (otherwise it would apply again at once).
        for key in SEASONAL_THEMES:
            season = season_of(key, today)
            if (
                season is not None
                and before.options.get(key) is not None
                and effective_activation_mode(key, states.get(key), today)
                == ActivationMode.automatic
            ):
                await record_seasonal_decision(db, user_id, key, season, opted_out_at=moment)
    if welcome_acknowledged is not None and acknowledged_season is not None:
        await record_welcome_acknowledgement(
            db,
            user_id,
            welcome_acknowledged,
            acknowledged_season,
            welcome_revision or 0,
            moment,
        )
    await db.flush()
    effective, source = await _effective(db, user_id, updated, policy, entitlement)
    return evaluate(
        effective,
        states,
        moment,
        zone,
        entitlement,
        await load_seasonal_states(db, user_id),
        source,
        welcome_revisions,
    )


async def clear_user_theme_preferences(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Remove a person's theme preferences, seasonal decisions and any
    seasonal enablement grant (anonymisation keeps the user row, so account
    deletion's cascade does not cover it). The caller commits."""
    await db.execute(delete(UserThemePreference).where(UserThemePreference.user_id == user_id))
    await db.execute(
        delete(UserSeasonalThemeState).where(UserSeasonalThemeState.user_id == user_id)
    )
    await db.execute(
        delete(UserSeasonalWelcomeAcknowledgement).where(
            UserSeasonalWelcomeAcknowledgement.user_id == user_id
        )
    )
    await db.execute(
        delete(UserSeasonalEnablementGrant).where(UserSeasonalEnablementGrant.user_id == user_id)
    )
