"""Personal app themes (Phase 1): registry, availability windows, the
preference state machine, the /users/me/appearance endpoints, platform-only
gating, data lifecycle and Home Migration classification.

See docs/architecture/app-themes.md and ADR 0015.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update
from test_child_login import _child_login, _configure_login, _make_home_with_child, new_client
from test_platform_subscriptions import admin_factory as admin_factory  # noqa: F401
from test_platform_subscriptions import admin_login
from test_platform_subscriptions import unsafe as admin_unsafe
from test_support_tickets import create_home, create_verified_user, unique_email, unsafe

from mykhaya import themes
from mykhaya.db import SessionFactory
from mykhaya.entitlements import PLAN_DEFINITIONS, ensure_home_subscription, known_entitlement_end
from mykhaya.main import app
from mykhaya.models import (
    FeatureFlag,
    FeatureKey,
    FeatureOverride,
    HomeEntitlementGrant,
    HomeSubscription,
    HouseholdRelationship,
    Membership,
    PermissionProfile,
    PlatformRole,
    PlatformTheme,
    PlatformThemeWindow,
    Role,
    SubscriptionPlan,
    SubscriptionProvider,
    SubscriptionStatus,
    User,
    UserThemePreference,
)
from mykhaya.module_registry import feature_modules, household_modules, module_definition
from mykhaya.themes import (
    MAX_EVALUATION_TTL,
    NOT_ENTITLED,
    AnnualRange,
    AvailabilityWindow,
    EntitlementContext,
    MonthDay,
    Occurrence,
    PreferenceState,
    ThemeKey,
    ThemeSelectionError,
    ThemeState,
    ThemeWindowError,
    WindowKind,
    apply_change,
    availability,
    evaluate,
    local_midnight,
    validate_window,
)
from mykhaya.tools.home_migration import (
    ENVIRONMENT_LOCAL_TABLES,
    PERSONAL_PREFERENCE_TABLES,
    TABLE_CLASSIFICATIONS,
    TABLE_ORDER,
    validate_schema_coverage,
)

LONDON = ZoneInfo("Europe/London")
AUCKLAND = ZoneInfo("Pacific/Auckland")
LOS_ANGELES = ZoneInfo("America/Los_Angeles")
ORIGIN = "http://localhost:8080"
ADMIN_ORIGIN = "http://admin.localhost:8080"

CHRISTMAS_WINDOW = AvailabilityWindow(
    WindowKind.annual, start_month=12, start_day=1, end_month=1, end_day=1
)
ON = {ThemeKey.christmas: ThemeState(enabled=True, windows=(CHRISTMAS_WINDOW,))}
OFF = {ThemeKey.christmas: ThemeState(enabled=False, windows=(CHRISTMAS_WINDOW,))}
# A Home in which the person holds the seasonal-themes entitlement.
HOME = uuid.UUID("00000000-0000-7000-8000-0000000000a1")
PAID = EntitlementContext(home_id=HOME, entitled=True)


def at(zone: ZoneInfo, *parts: int) -> datetime:
    """An aware UTC instant for a local wall-clock time in `zone`."""
    return datetime(*parts, tzinfo=zone).astimezone(UTC)  # type: ignore[misc]


def choose(
    current: PreferenceState,
    now: datetime,
    states: dict[ThemeKey, ThemeState] = ON,
    zone: ZoneInfo = LONDON,
    entitlement: EntitlementContext = PAID,
    **change: object,
) -> PreferenceState:
    given = "selected_theme" in change
    return apply_change(
        current,
        evaluate(current, states, now, zone, entitlement),
        now,
        seasonal_themes_enabled=change.get("seasonal_themes_enabled"),  # type: ignore[arg-type]
        selected_theme=change.get("selected_theme"),  # type: ignore[arg-type]
        selected_theme_given=given,
        entitlement=entitlement,
    )


# --- Registry and window model ------------------------------------------------


def test_registry_has_permanent_classic_and_constrained_christmas() -> None:
    assert themes.DEFAULT_THEME == ThemeKey.classic
    assert themes.THEMES[ThemeKey.classic].seasonal is False
    assert themes.SEASONAL_THEMES == frozenset({ThemeKey.christmas})
    permitted = themes.THEMES[ThemeKey.christmas].permitted
    assert permitted == AnnualRange(MonthDay(12, 1), MonthDay(1, 1))
    # Classic is available whatever the database says.
    assert availability(ThemeKey.classic, None, date(2026, 6, 1)) == Occurrence(date.min, None)


def test_seasonal_theme_must_declare_a_permitted_range() -> None:
    with pytest.raises(ValueError):
        themes.ThemeDefinition(ThemeKey.christmas, "X", seasonal=True)


@pytest.mark.parametrize(("month", "day"), [(2, 29), (2, 30), (4, 31), (13, 1), (0, 1), (1, 0)])
def test_month_day_rejects_dates_that_do_not_exist_every_year(month: int, day: int) -> None:
    with pytest.raises(ThemeWindowError):
        MonthDay(month, day)


def test_annual_range_wraps_the_year_end() -> None:
    christmas = AnnualRange(MonthDay(12, 1), MonthDay(1, 1))
    season = Occurrence(date(2026, 12, 1), date(2027, 1, 1))
    assert christmas.occurrence_containing(date(2026, 12, 1)) == season
    assert christmas.occurrence_containing(date(2026, 12, 31)) == season
    assert christmas.occurrence_containing(date(2027, 1, 1)) is None
    assert christmas.occurrence_containing(date(2026, 11, 30)) is None
    assert christmas.occurrence_containing(date(2026, 7, 1)) is None
    spring = AnnualRange(MonthDay(3, 1), MonthDay(3, 15))
    assert spring.occurrence_containing(date(2027, 3, 14)) == Occurrence(
        date(2027, 3, 1), date(2027, 3, 15)
    )
    assert spring.occurrence_containing(date(2027, 3, 15)) is None
    wraps_mid = AnnualRange(MonthDay(11, 15), MonthDay(2, 1))
    assert wraps_mid.occurrence_containing(date(2027, 1, 20)) == Occurrence(
        date(2026, 11, 15), date(2027, 2, 1)
    )


@pytest.mark.parametrize(
    "window",
    [
        CHRISTMAS_WINDOW,
        AvailabilityWindow(
            WindowKind.annual, start_month=12, start_day=10, end_month=12, end_day=27
        ),
        AvailabilityWindow(WindowKind.annual, start_month=12, start_day=24, end_month=1, end_day=1),
        AvailabilityWindow(WindowKind.single_day, start_date=date(2026, 12, 25)),
        AvailabilityWindow(WindowKind.single_day, start_date=date(2026, 12, 31)),
        AvailabilityWindow(
            WindowKind.one_off, start_date=date(2026, 12, 20), end_date=date(2027, 1, 1)
        ),
    ],
)
def test_windows_inside_the_christmas_range_are_accepted(window: AvailabilityWindow) -> None:
    validate_window(ThemeKey.christmas, window)


@pytest.mark.parametrize(
    "window",
    [
        # Outside 1 December inclusive .. 1 January exclusive.
        AvailabilityWindow(
            WindowKind.annual, start_month=11, start_day=30, end_month=12, end_day=5
        ),
        AvailabilityWindow(WindowKind.annual, start_month=12, start_day=1, end_month=1, end_day=2),
        AvailabilityWindow(
            WindowKind.annual, start_month=12, start_day=20, end_month=12, end_day=10
        ),
        AvailabilityWindow(WindowKind.annual, start_month=12, start_day=1, end_month=12, end_day=1),
        AvailabilityWindow(WindowKind.single_day, start_date=date(2026, 11, 30)),
        AvailabilityWindow(WindowKind.single_day, start_date=date(2027, 1, 1)),
        AvailabilityWindow(
            WindowKind.one_off, start_date=date(2026, 12, 20), end_date=date(2027, 1, 2)
        ),
        AvailabilityWindow(
            WindowKind.one_off, start_date=date(2026, 12, 20), end_date=date(2026, 12, 20)
        ),
        AvailabilityWindow(WindowKind.permanent),
        # Malformed shapes.
        AvailabilityWindow(WindowKind.annual, start_month=12, start_day=1),
        AvailabilityWindow(
            WindowKind.single_day, start_date=date(2026, 12, 25), end_date=date(2026, 12, 26)
        ),
        AvailabilityWindow(WindowKind.one_off, start_date=date(2026, 12, 25)),
        AvailabilityWindow(
            WindowKind.single_day, start_month=12, start_day=1, start_date=date(2026, 12, 2)
        ),
    ],
)
def test_windows_outside_the_range_or_malformed_are_rejected(window: AvailabilityWindow) -> None:
    with pytest.raises(ThemeWindowError):
        validate_window(ThemeKey.christmas, window)


def test_classic_cannot_have_a_window() -> None:
    with pytest.raises(ThemeWindowError):
        validate_window(ThemeKey.classic, AvailabilityWindow(WindowKind.permanent))


# --- Availability --------------------------------------------------------------


def test_christmas_boundaries_are_start_inclusive_and_end_exclusive() -> None:
    state = ON[ThemeKey.christmas]
    assert availability(ThemeKey.christmas, state, date(2026, 11, 30)) is None
    assert availability(ThemeKey.christmas, state, date(2026, 12, 1)) == Occurrence(
        date(2026, 12, 1), date(2027, 1, 1)
    )
    assert availability(ThemeKey.christmas, state, date(2026, 12, 31)) is not None
    assert availability(ThemeKey.christmas, state, date(2027, 1, 1)) is None


def test_a_disabled_or_unconfigured_theme_is_never_available() -> None:
    assert availability(ThemeKey.christmas, OFF[ThemeKey.christmas], date(2026, 12, 10)) is None
    assert availability(ThemeKey.christmas, None, date(2026, 12, 10)) is None
    assert availability(ThemeKey.christmas, ThemeState(enabled=True), date(2026, 12, 10)) is None


def test_a_bad_stored_window_can_never_widen_availability() -> None:
    # Defence in depth: even if a row outside the permitted range reached
    # the database, Christmas is never available outside December.
    wide = ThemeState(
        enabled=True,
        windows=(
            AvailabilityWindow(WindowKind.permanent),
            AvailabilityWindow(
                WindowKind.annual, start_month=11, start_day=1, end_month=2, end_day=1
            ),
        ),
    )
    for day in (date(2026, 11, 15), date(2027, 1, 1), date(2027, 1, 20), date(2026, 6, 1)):
        assert availability(ThemeKey.christmas, wide, day) is None


def test_overlapping_windows_merge_and_single_days_stand_alone() -> None:
    state = ThemeState(
        enabled=True,
        windows=(
            AvailabilityWindow(
                WindowKind.annual, start_month=12, start_day=10, end_month=12, end_day=20
            ),
            AvailabilityWindow(
                WindowKind.one_off, start_date=date(2026, 12, 15), end_date=date(2026, 12, 27)
            ),
            AvailabilityWindow(WindowKind.single_day, start_date=date(2026, 12, 31)),
        ),
    )
    assert availability(ThemeKey.christmas, state, date(2026, 12, 16)) == Occurrence(
        date(2026, 12, 10), date(2026, 12, 27)
    )
    assert availability(ThemeKey.christmas, state, date(2026, 12, 28)) is None
    assert availability(ThemeKey.christmas, state, date(2026, 12, 31)) == Occurrence(
        date(2026, 12, 31), date(2027, 1, 1)
    )
    # A one-off window does not recur.
    assert availability(ThemeKey.christmas, state, date(2027, 12, 16)) == Occurrence(
        date(2027, 12, 10), date(2027, 12, 20)
    )


# --- Timezones, DST and expiry ------------------------------------------------------


def test_eligibility_uses_the_effective_timezone_not_utc() -> None:
    # 30 November 11:30 UTC is already 1 December in Auckland.
    instant = datetime(2026, 11, 30, 11, 30, tzinfo=UTC)
    assert evaluate(PreferenceState(), ON, instant, AUCKLAND, PAID).themes[1].available is True
    assert evaluate(PreferenceState(), ON, instant, LONDON, PAID).themes[1].available is False
    # 31 December 12:00 UTC is already 1 January in Auckland.
    late = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    assert evaluate(PreferenceState(), ON, late, AUCKLAND, PAID).themes[1].available is False
    assert evaluate(PreferenceState(), ON, late, LONDON, PAID).themes[1].available is True
    assert evaluate(PreferenceState(), ON, late, LOS_ANGELES, PAID).themes[1].available is True


def test_a_traveller_follows_their_current_effective_timezone() -> None:
    chosen = choose(
        PreferenceState(),
        at(LONDON, 2026, 12, 2, 9),
        seasonal_themes_enabled=True,
        selected_theme=ThemeKey.christmas,
    )
    instant = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    assert evaluate(chosen, ON, instant, LONDON, PAID).effective_theme == ThemeKey.christmas
    # Same instant once their timezone is Auckland: it is already 1 January.
    assert evaluate(chosen, ON, instant, AUCKLAND, PAID).effective_theme == ThemeKey.classic


def test_valid_until_never_passes_the_next_local_midnight_or_the_ttl() -> None:
    near_midnight = at(LONDON, 2026, 12, 31, 23, 55)
    result = evaluate(PreferenceState(), ON, near_midnight, LONDON, PAID)
    assert result.valid_until == at(LONDON, 2027, 1, 1, 0, 0)
    morning = at(LONDON, 2026, 12, 10, 9, 0)
    assert evaluate(PreferenceState(), ON, morning, LONDON, PAID).valid_until == (
        morning + MAX_EVALUATION_TTL
    )
    assert MAX_EVALUATION_TTL <= timedelta(minutes=15)


def test_an_open_app_crossing_midnight_reverts_at_the_boundary() -> None:
    chosen = choose(
        PreferenceState(),
        at(LONDON, 2026, 12, 20, 18),
        seasonal_themes_enabled=True,
        selected_theme=ThemeKey.christmas,
    )
    before = evaluate(chosen, ON, at(LONDON, 2026, 12, 31, 23, 59, 59), LONDON, PAID)
    assert before.effective_theme == ThemeKey.christmas
    # A client must re-evaluate by valid_until; doing so yields Classic.
    after = evaluate(chosen, ON, before.valid_until, LONDON, PAID)
    assert after.effective_theme == ThemeKey.classic
    assert after.selected_theme is None
    # A device resumed days later (or holding a stale cached answer) gets Classic too.
    resumed = evaluate(chosen, ON, at(LONDON, 2027, 1, 4, 8), LONDON, PAID)
    assert resumed.effective_theme == ThemeKey.classic


@pytest.mark.parametrize(
    "zone_name",
    [
        "Europe/London",
        "America/Santiago",
        "America/Havana",
        "Asia/Beirut",
        "Pacific/Apia",
        "Australia/Lord_Howe",
        "America/Asuncion",
    ],
)
def test_local_midnight_is_the_true_start_of_day_including_dst_days(zone_name: str) -> None:
    zone = ZoneInfo(zone_name)
    day = date(2026, 1, 1)
    while day.year == 2026:
        instant = local_midnight(day, zone)
        assert instant.astimezone(zone).date() == day
        assert (instant - timedelta(microseconds=1)).astimezone(zone).date() < day
        day += timedelta(days=1)


def test_available_until_is_the_end_of_the_window_in_local_time() -> None:
    result = evaluate(PreferenceState(), ON, at(AUCKLAND, 2026, 12, 5, 9), AUCKLAND)
    christmas = next(option for option in result.themes if option.key == ThemeKey.christmas)
    assert christmas.available_until == at(AUCKLAND, 2027, 1, 1, 0, 0)
    assert result.timezone == "Pacific/Auckland"


# --- Preference state machine ------------------------------------------------------


def test_defaults_are_classic_with_seasonal_themes_off() -> None:
    result = evaluate(PreferenceState(), ON, at(LONDON, 2026, 12, 10, 9), LONDON)
    assert result.effective_theme == ThemeKey.classic
    assert result.seasonal_themes_enabled is False
    assert result.selected_theme is None


def test_enabling_seasonal_themes_does_not_activate_christmas() -> None:
    now = at(LONDON, 2026, 12, 10, 9)
    state = choose(PreferenceState(), now, seasonal_themes_enabled=True)
    assert state.seasonal_themes_enabled is True
    assert state.selected_theme is None
    assert evaluate(state, ON, now, LONDON, PAID).effective_theme == ThemeKey.classic


def test_choosing_christmas_requires_seasonal_themes_on() -> None:
    with pytest.raises(ThemeSelectionError) as refused:
        choose(PreferenceState(), at(LONDON, 2026, 12, 10, 9), selected_theme=ThemeKey.christmas)
    assert refused.value.code == "seasonal_themes_disabled"
    with pytest.raises(ThemeSelectionError):
        choose(
            PreferenceState(),
            at(LONDON, 2026, 12, 10, 9),
            seasonal_themes_enabled=False,
            selected_theme=ThemeKey.christmas,
        )


def test_choosing_an_unavailable_theme_is_refused() -> None:
    enabled = PreferenceState(seasonal_themes_enabled=True)
    with pytest.raises(ThemeSelectionError) as november:
        choose(enabled, at(LONDON, 2026, 11, 30, 23, 59), selected_theme=ThemeKey.christmas)
    assert november.value.code == "theme_unavailable"
    with pytest.raises(ThemeSelectionError):
        choose(enabled, at(LONDON, 2026, 12, 10), OFF, selected_theme=ThemeKey.christmas)


def test_a_selection_records_its_season_and_expires_with_it() -> None:
    now = at(LONDON, 2026, 12, 3, 8)
    state = choose(
        PreferenceState(), now, seasonal_themes_enabled=True, selected_theme=ThemeKey.christmas
    )
    assert state.selection_starts_on == date(2026, 12, 1)
    assert state.selection_ends_on == date(2027, 1, 1)
    assert state.selected_at == now
    assert evaluate(state, ON, now, LONDON, PAID).effective_theme == ThemeKey.christmas
    assert evaluate(state, ON, at(LONDON, 2027, 1, 1), LONDON, PAID).effective_theme == (
        ThemeKey.classic
    )


def test_christmas_never_reactivates_the_following_year() -> None:
    state = choose(
        PreferenceState(),
        at(LONDON, 2026, 12, 3),
        seasonal_themes_enabled=True,
        selected_theme=ThemeKey.christmas,
    )
    next_year = evaluate(state, ON, at(LONDON, 2027, 12, 5, 9), LONDON, PAID)
    assert next_year.effective_theme == ThemeKey.classic
    assert next_year.selected_theme is None
    # Christmas is offered again; the person has to choose it again.
    assert next(o for o in next_year.themes if o.key == ThemeKey.christmas).available is True
    rechosen = choose(state, at(LONDON, 2027, 12, 5, 9), selected_theme=ThemeKey.christmas)
    assert rechosen.selection_ends_on == date(2028, 1, 1)


def test_turning_seasonal_themes_off_clears_the_choice_for_good() -> None:
    now = at(LONDON, 2026, 12, 3)
    chosen = choose(
        PreferenceState(), now, seasonal_themes_enabled=True, selected_theme=ThemeKey.christmas
    )
    off = choose(chosen, now, seasonal_themes_enabled=False)
    assert off == PreferenceState(seasonal_themes_enabled=False)
    back_on = choose(off, now, seasonal_themes_enabled=True)
    assert evaluate(back_on, ON, now, LONDON, PAID).effective_theme == ThemeKey.classic


def test_choosing_classic_or_null_restores_classic() -> None:
    now = at(LONDON, 2026, 12, 3)
    chosen = choose(
        PreferenceState(), now, seasonal_themes_enabled=True, selected_theme=ThemeKey.christmas
    )
    for value in (ThemeKey.classic, None):
        restored = choose(chosen, now, selected_theme=value)
        assert restored == PreferenceState(seasonal_themes_enabled=True)


def test_the_kill_switch_takes_effect_immediately_and_a_reset_prevents_revival() -> None:
    now = at(LONDON, 2026, 12, 3, 10)
    chosen = choose(
        PreferenceState(), now, seasonal_themes_enabled=True, selected_theme=ThemeKey.christmas
    )
    assert evaluate(chosen, OFF, now, LONDON, PAID).effective_theme == ThemeKey.classic
    # Switched back on in the same season with no reset: the person's own
    # explicit choice for this season still stands.
    assert evaluate(chosen, ON, now, LONDON, PAID).effective_theme == ThemeKey.christmas
    # With a reset recorded after the choice, it never comes back by itself.
    reset = {
        ThemeKey.christmas: ThemeState(
            enabled=True, windows=(CHRISTMAS_WINDOW,), selections_reset_at=now + timedelta(hours=1)
        )
    }
    later = now + timedelta(hours=2)
    assert evaluate(chosen, reset, later, LONDON, PAID).effective_theme == ThemeKey.classic
    rechosen = choose(chosen, later, reset, selected_theme=ThemeKey.christmas)
    assert evaluate(rechosen, reset, later, LONDON, PAID).effective_theme == ThemeKey.christmas


def test_an_unknown_stored_selection_fails_closed() -> None:
    stored = PreferenceState(
        seasonal_themes_enabled=True,
        selected_theme="halloween",
        selection_home_id=HOME,
        selected_at=at(LONDON, 2026, 12, 3),
        selection_starts_on=date(2026, 12, 1),
        selection_ends_on=date(2027, 1, 1),
    )
    assert evaluate(stored, ON, at(LONDON, 2026, 12, 4), LONDON, PAID).effective_theme == (
        ThemeKey.classic
    )


# --- Registry, gating and Home Migration -----------------------------------------------


def test_app_themes_is_platform_only_and_never_home_manageable() -> None:
    definition = module_definition(FeatureKey.app_themes.value)
    assert definition.home_admin_manageable is False
    assert definition.home_override_allowed is False
    assert definition.household_toggleable is False
    assert definition.default_enabled is False
    assert definition in feature_modules()
    # Listed for completeness, but every Home-facing listing filters on
    # home_admin_manageable, so it never reaches Module Management or nav.
    assert definition in household_modules()
    others = [m for m in feature_modules() if m.id != FeatureKey.app_themes.value]
    assert all(m.home_override_allowed for m in others)


def test_home_migration_classifies_theme_tables() -> None:
    validate_schema_coverage()
    assert TABLE_CLASSIFICATIONS["platform_themes"] == "ENVIRONMENT_LOCAL"
    assert TABLE_CLASSIFICATIONS["platform_theme_windows"] == "ENVIRONMENT_LOCAL"
    assert {"platform_themes", "platform_theme_windows"} <= ENVIRONMENT_LOCAL_TABLES
    assert "platform_themes" not in TABLE_ORDER
    assert "platform_theme_windows" not in TABLE_ORDER
    assert TABLE_CLASSIFICATIONS["user_theme_preferences"] == "MIGRATE"
    assert "user_theme_preferences" in TABLE_ORDER
    assert TABLE_ORDER.index("user_theme_preferences") > TABLE_ORDER.index("users")
    assert "user_theme_preferences" in PERSONAL_PREFERENCE_TABLES
    # Per-season opt-outs and welcome acknowledgements stay in their
    # environment (ADR 0015 amendment).
    assert TABLE_CLASSIFICATIONS["user_seasonal_theme_states"] == "ENVIRONMENT_LOCAL"
    assert "user_seasonal_theme_states" not in TABLE_ORDER


# --- Database seeds and constraints ---------------------------------------------------


@pytest.mark.asyncio
async def test_migration_seeds_everything_disabled() -> None:
    async with SessionFactory() as db:
        flag = await db.scalar(select(FeatureFlag).where(FeatureFlag.key == FeatureKey.app_themes))
        theme = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == "christmas"))
        windows = (
            await db.scalars(
                select(PlatformThemeWindow).where(PlatformThemeWindow.theme_key == "christmas")
            )
        ).all()
    assert flag is not None and flag.release_state == "internal"
    assert theme is not None
    # Fixtures below switch these on only inside a test and restore them.
    assert flag.enabled is False
    assert theme.enabled is False
    assert [(w.kind, w.start_month, w.start_day, w.end_month, w.end_day) for w in windows] == [
        ("annual", 12, 1, 1, 1)
    ]


@pytest.mark.asyncio
async def test_database_constraints_reject_malformed_rows() -> None:
    from sqlalchemy.exc import IntegrityError

    bad_rows = [
        PlatformTheme(theme_key="classic"),
        PlatformTheme(theme_key="halloween"),
        PlatformThemeWindow(theme_key="christmas", kind="annual", start_month=12, start_day=1),
        PlatformThemeWindow(
            theme_key="christmas",
            kind="annual",
            start_month=2,
            start_day=29,
            end_month=3,
            end_day=1,
        ),
        PlatformThemeWindow(
            theme_key="christmas",
            kind="one_off",
            start_date=date(2026, 12, 5),
            end_date=date(2026, 12, 5),
        ),
        PlatformThemeWindow(theme_key="christmas", kind="sometimes"),
    ]
    for row in bad_rows:
        async with SessionFactory() as db:
            db.add(row)
            with pytest.raises(IntegrityError):
                await db.commit()


# --- Entitlement: pure state machine ------------------------------------------------


def test_free_context_locks_seasonal_themes_and_refuses_activation() -> None:
    now = at(LONDON, 2026, 12, 10, 9)
    free = EntitlementContext(home_id=HOME, entitled=False)
    result = evaluate(PreferenceState(), ON, now, LONDON, free)
    assert result.seasonal_themes_entitled is False
    assert {o.key: o.locked for o in result.themes} == {
        ThemeKey.classic: False,
        ThemeKey.christmas: True,
    }
    # Classic is still available and effective without any entitlement.
    assert result.effective_theme == ThemeKey.classic
    for change in (
        {"seasonal_themes_enabled": True},
        {"seasonal_themes_enabled": True, "selected_theme": ThemeKey.christmas},
    ):
        with pytest.raises(ThemeSelectionError) as refused:
            choose(PreferenceState(), now, entitlement=free, **change)
        assert refused.value.code == "not_entitled"
    # Turning off and restoring Classic never need an entitlement.
    on = PreferenceState(seasonal_themes_enabled=True)
    assert choose(on, now, entitlement=free, seasonal_themes_enabled=False) == PreferenceState()
    assert choose(on, now, entitlement=free, selected_theme=ThemeKey.classic) == on


def test_a_personal_choice_applies_wherever_the_active_home_entitles_the_person() -> None:
    now = at(LONDON, 2026, 12, 10, 9)
    chosen = choose(
        PreferenceState(), now, seasonal_themes_enabled=True, selected_theme=ThemeKey.christmas
    )
    assert chosen.selection_home_id == HOME
    assert evaluate(chosen, ON, now, LONDON, PAID).effective_theme == ThemeKey.christmas
    # Another Home that entitles the person: the personal choice applies there too.
    other_paid = EntitlementContext(home_id=uuid.uuid4(), entitled=True)
    assert evaluate(chosen, ON, now, LONDON, other_paid).effective_theme == ThemeKey.christmas
    # An ineligible Home, or no Home: Classic, and the choice itself is untouched.
    other_free = EntitlementContext(home_id=uuid.uuid4(), entitled=False)
    for context in (other_free, NOT_ENTITLED):
        result = evaluate(chosen, ON, now, LONDON, context)
        assert result.effective_theme == ThemeKey.classic
        assert result.seasonal_themes_entitled is False
    # Back in the entitled Home within the season: restored.
    assert evaluate(chosen, ON, now, LONDON, PAID).effective_theme == ThemeKey.christmas


def test_valid_until_never_passes_a_known_entitlement_end() -> None:
    now = at(LONDON, 2026, 12, 10, 9)
    ending = EntitlementContext(
        home_id=HOME, entitled=True, entitled_until=now + timedelta(minutes=4)
    )
    assert evaluate(PreferenceState(), ON, now, LONDON, ending).valid_until == (
        now + timedelta(minutes=4)
    )
    far = EntitlementContext(home_id=HOME, entitled=True, entitled_until=now + timedelta(days=9))
    assert evaluate(PreferenceState(), ON, now, LONDON, far).valid_until == now + MAX_EVALUATION_TTL


def test_known_entitlement_end_mirrors_the_central_expiry_rules() -> None:
    end = datetime(2027, 1, 5, tzinfo=UTC)
    stripe = HomeSubscription(
        plan=SubscriptionPlan.family,
        provider=SubscriptionProvider.stripe,
        status=SubscriptionStatus.cancel_at_period_end,
        current_period_end=end,
    )
    assert known_entitlement_end(stripe) == end
    stripe.status = SubscriptionStatus.active
    assert known_entitlement_end(stripe) is None
    gift = HomeSubscription(
        plan=SubscriptionPlan.ultimate,
        provider=SubscriptionProvider.complimentary,
        status=SubscriptionStatus.active,
        complimentary_expires_at=end,
    )
    assert known_entitlement_end(gift) == end
    gift.complimentary_expires_at = None
    assert known_entitlement_end(gift) is None
    assert known_entitlement_end(None) is None


def test_the_entitlement_is_family_and_ultimate_only_and_reusable() -> None:
    assert themes.SEASONAL_THEMES_ENTITLEMENT == "seasonal_themes.enabled"
    assert PLAN_DEFINITIONS[SubscriptionPlan.free].booleans["seasonal_themes.enabled"] is False
    assert PLAN_DEFINITIONS[SubscriptionPlan.family].booleans["seasonal_themes.enabled"] is True
    assert PLAN_DEFINITIONS[SubscriptionPlan.ultimate].booleans["seasonal_themes.enabled"] is True


# --- Endpoints -------------------------------------------------------------------------

PATH = "/api/v1/users/me/appearance"
CHRISTMAS = {"seasonal_themes_enabled": True, "selected_theme": "christmas"}


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as value:
        yield value


async def _set_platform(
    *, feature: bool, christmas: bool, reset_at: datetime | None = None
) -> None:
    async with SessionFactory() as db:
        await db.execute(
            update(FeatureFlag)
            .where(FeatureFlag.key == FeatureKey.app_themes)
            .values(enabled=feature)
        )
        await db.execute(
            update(PlatformTheme)
            .where(PlatformTheme.theme_key == "christmas")
            .values(enabled=christmas, selections_reset_at=reset_at)
        )
        await db.commit()


@pytest.fixture
async def themes_on(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Feature and Christmas on, theme clock pinned to 10 December 2026 09:00
    London. Subscription expiry keeps using the real clock, so plan states
    below are set relative to the real time."""
    monkeypatch.setattr(themes, "utc_now", lambda: at(LONDON, 2026, 12, 10, 9))
    await _set_platform(feature=True, christmas=True)
    yield
    await _set_platform(feature=False, christmas=False)


async def _signed_in(client: AsyncClient, prefix: str) -> uuid.UUID:
    return await create_verified_user(client, unique_email(prefix), "Theme Tester")


async def _set_plan(
    home_id: uuid.UUID,
    plan: SubscriptionPlan,
    *,
    provider: SubscriptionProvider = SubscriptionProvider.complimentary,
    status: SubscriptionStatus = SubscriptionStatus.active,
    current_period_end: datetime | None = None,
    complimentary_expires_at: datetime | None = None,
    complimentary_source: str | None = None,
) -> None:
    """Write subscription state directly; the central resolver decides what it means."""
    async with SessionFactory() as db:
        subscription = await ensure_home_subscription(db, home_id)
        subscription.plan = plan
        subscription.provider = provider
        subscription.status = status
        subscription.current_period_end = current_period_end
        subscription.complimentary_expires_at = complimentary_expires_at
        subscription.complimentary_source = complimentary_source
        await db.commit()


async def _owner(
    client: AsyncClient, prefix: str, plan: SubscriptionPlan | None = SubscriptionPlan.family
) -> tuple[uuid.UUID, uuid.UUID]:
    user_id = await _signed_in(client, prefix)
    home_id = await create_home(client, "Theme Home")
    if plan is not None:
        await _set_plan(home_id, plan)
    return user_id, home_id


async def _get(client: AsyncClient, home_id: uuid.UUID | None) -> dict:
    params = {"home_id": str(home_id)} if home_id else {}
    response = await client.get(PATH, params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def _put(client: AsyncClient, home_id: uuid.UUID | None, body: dict):
    payload = {**body, **({"home_id": str(home_id)} if home_id else {})}
    return await unsafe(client, "PUT", PATH, json=payload)


@pytest.mark.asyncio
async def test_endpoints_do_not_exist_while_the_feature_is_off(client: AsyncClient) -> None:
    await _set_platform(feature=False, christmas=True)
    try:
        _, home_id = await _owner(client, "themes-off")
        assert (await client.get(PATH)).status_code == 404
        assert (await _put(client, home_id, {"seasonal_themes_enabled": True})).status_code == 404
    finally:
        await _set_platform(feature=False, christmas=False)


@pytest.mark.asyncio
async def test_anonymous_requests_are_rejected(client: AsyncClient, themes_on: None) -> None:
    assert (await client.get(PATH)).status_code == 401
    put = await unsafe(client, "PUT", PATH, json={"seasonal_themes_enabled": True})
    assert put.status_code in {401, 403}


@pytest.mark.asyncio
async def test_default_appearance_is_classic_and_not_cacheable(
    client: AsyncClient, themes_on: None
) -> None:
    user_id, home_id = await _owner(client, "themes-default")
    response = await client.get(PATH, params={"home_id": str(home_id)})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["effective_theme"] == "classic"
    assert body["seasonal_themes_enabled"] is False
    assert body["seasonal_themes_entitled"] is True
    assert body["selected_theme"] is None
    assert body["timezone"] == "Europe/London"
    assert {t["key"]: (t["available"], t["locked"]) for t in body["themes"]} == {
        "classic": (True, False),
        "christmas": (True, False),
    }
    async with SessionFactory() as db:
        assert (
            await db.scalar(
                select(UserThemePreference).where(UserThemePreference.user_id == user_id)
            )
            is None
        )


@pytest.mark.asyncio
async def test_full_selection_flow_over_http(client: AsyncClient, themes_on: None) -> None:
    _, home = await _owner(client, "themes-flow")
    refused = await _put(client, home, {"selected_theme": "christmas"})
    assert refused.status_code == 409
    enabled = await _put(client, home, {"seasonal_themes_enabled": True})
    assert enabled.status_code == 200
    assert enabled.json()["effective_theme"] == "classic"
    chosen = await _put(client, home, {"selected_theme": "christmas"})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["effective_theme"] == "christmas"
    assert (await _get(client, home))["effective_theme"] == "christmas"
    restored = await _put(client, home, {"selected_theme": None})
    assert restored.json()["effective_theme"] == "classic"
    assert restored.json()["seasonal_themes_enabled"] is True
    assert (await _put(client, home, {"selected_theme": "christmas"})).json()[
        "effective_theme"
    ] == "christmas"
    off = (await _put(client, home, {"seasonal_themes_enabled": False})).json()
    assert (off["seasonal_themes_enabled"], off["selected_theme"], off["effective_theme"]) == (
        False,
        None,
        "classic",
    )


# --- Entitlement over HTTP ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_free_plan_cannot_activate_but_can_see_locked_themes(
    client: AsyncClient, themes_on: None
) -> None:
    _, home = await _owner(client, "themes-free", plan=None)
    body = await _get(client, home)
    assert body["seasonal_themes_entitled"] is False
    assert body["effective_theme"] == "classic"
    christmas = next(t for t in body["themes"] if t["key"] == "christmas")
    assert (christmas["available"], christmas["locked"]) == (True, True)
    for payload in ({"seasonal_themes_enabled": True}, CHRISTMAS):
        refused = await _put(client, home, payload)
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"]["code"] == "plan_feature_unavailable"
        assert refused.json()["detail"]["entitlement"] == "seasonal_themes.enabled"
    # Classic and switching off always work.
    assert (await _put(client, home, {"selected_theme": "classic"})).status_code == 200
    assert (await _put(client, home, {"seasonal_themes_enabled": False})).status_code == 200


@pytest.mark.asyncio
async def test_without_a_home_context_everything_seasonal_is_locked(
    client: AsyncClient, themes_on: None
) -> None:
    await _owner(client, "themes-nohome")
    body = await _get(client, None)
    assert body["seasonal_themes_entitled"] is False
    assert (await _put(client, None, CHRISTMAS)).status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "state",
    [
        {"plan": SubscriptionPlan.family},
        {"plan": SubscriptionPlan.ultimate},
        # Founding Beta's lifetime complimentary Ultimate.
        {"plan": SubscriptionPlan.ultimate, "complimentary_source": "founding_beta_lifetime"},
        # Other complimentary access, still within its expiry.
        {"plan": SubscriptionPlan.family, "complimentary_expires_at": "future"},
        # Trials and the existing past_due grace period are honoured.
        {
            "plan": SubscriptionPlan.family,
            "provider": SubscriptionProvider.stripe,
            "status": SubscriptionStatus.trialing,
        },
        {
            "plan": SubscriptionPlan.ultimate,
            "provider": SubscriptionProvider.stripe,
            "status": SubscriptionStatus.past_due,
        },
        # A scheduled cancellation stays paid until its period end.
        {
            "plan": SubscriptionPlan.family,
            "provider": SubscriptionProvider.stripe,
            "status": SubscriptionStatus.cancel_at_period_end,
            "current_period_end": "future",
        },
    ],
)
async def test_eligible_plans_can_activate(
    client: AsyncClient, themes_on: None, state: dict
) -> None:
    _, home = await _owner(client, "themes-paid", plan=None)
    future = datetime.now(UTC) + timedelta(days=20)
    resolved = {k: (future if v == "future" else v) for k, v in state.items()}
    await _set_plan(home, resolved.pop("plan"), **resolved)
    chosen = await _put(client, home, CHRISTMAS)
    assert chosen.status_code == 200, (state, chosen.text)
    assert chosen.json()["effective_theme"] == "christmas"
    assert chosen.json()["seasonal_themes_entitled"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lapse",
    [
        {"plan": SubscriptionPlan.free, "provider": SubscriptionProvider.free},
        {
            "plan": SubscriptionPlan.family,
            "provider": SubscriptionProvider.stripe,
            "status": SubscriptionStatus.cancelled,
        },
        {
            "plan": SubscriptionPlan.family,
            "provider": SubscriptionProvider.stripe,
            "status": SubscriptionStatus.cancel_at_period_end,
            "current_period_end": "past",
        },
        {"plan": SubscriptionPlan.ultimate, "complimentary_expires_at": "past"},
    ],
)
async def test_losing_the_entitlement_restores_classic_and_upgrading_never_reactivates(
    client: AsyncClient, themes_on: None, lapse: dict
) -> None:
    user_id, home = await _owner(client, "themes-lapse")
    assert (await _put(client, home, CHRISTMAS)).json()["effective_theme"] == "christmas"
    past = datetime.now(UTC) - timedelta(minutes=5)
    resolved = {k: (past if v == "past" else v) for k, v in lapse.items()}
    await _set_plan(home, resolved.pop("plan"), **resolved)
    after = await _get(client, home)
    assert after["effective_theme"] == "classic"
    assert after["seasonal_themes_entitled"] is False
    assert after["selected_theme"] is None
    assert (await _put(client, home, {"selected_theme": "christmas"})).status_code == 403
    # Upgrading again makes Christmas selectable but never selects it.
    await _set_plan(home, SubscriptionPlan.ultimate)
    upgraded = await _get(client, home)
    assert upgraded["seasonal_themes_entitled"] is True
    assert upgraded["effective_theme"] == "classic"
    async with SessionFactory() as db:
        row = await db.scalar(
            select(UserThemePreference).where(UserThemePreference.user_id == user_id)
        )
        assert row is not None and row.selected_theme is None


@pytest.mark.asyncio
async def test_accepted_limitation_lapse_and_regain_unobserved_within_the_season(
    client: AsyncClient, themes_on: None
) -> None:
    """Owner-accepted limitation (Phase 1 review, decision 1.3): if the
    entitlement lapses and is regained with no evaluation in that Home in
    between, the earlier choice for this season applies again. It still never
    survives into the next season, and an ineligible state always shows Classic."""
    _, home = await _owner(client, "themes-unobserved")
    assert (await _put(client, home, CHRISTMAS)).json()["effective_theme"] == "christmas"
    await _set_plan(home, SubscriptionPlan.free, provider=SubscriptionProvider.free)
    await _set_plan(home, SubscriptionPlan.family)  # regained before any evaluation
    assert (await _get(client, home))["effective_theme"] == "christmas"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("before", "after"),
    [
        (SubscriptionPlan.free, SubscriptionPlan.family),
        (SubscriptionPlan.free, SubscriptionPlan.ultimate),
        (SubscriptionPlan.family, SubscriptionPlan.ultimate),
        (SubscriptionPlan.ultimate, SubscriptionPlan.family),
    ],
)
async def test_plan_changes_between_tiers(
    client: AsyncClient,
    themes_on: None,
    before: SubscriptionPlan,
    after: SubscriptionPlan,
) -> None:
    _, home = await _owner(client, "themes-tier", plan=before)
    if before == SubscriptionPlan.free:
        assert (await _put(client, home, CHRISTMAS)).status_code == 403
        await _set_plan(home, after)
        # Upgrade alone activates nothing.
        upgraded = await _get(client, home)
        assert (upgraded["seasonal_themes_entitled"], upgraded["effective_theme"]) == (
            True,
            "classic",
        )
        assert (await _put(client, home, CHRISTMAS)).json()["effective_theme"] == "christmas"
    else:
        assert (await _put(client, home, CHRISTMAS)).json()["effective_theme"] == "christmas"
        await _set_plan(home, after)
        # Moving between eligible tiers keeps the explicit choice.
        assert (await _get(client, home))["effective_theme"] == "christmas"


async def _add_member(
    home_id: uuid.UUID, user_id: uuid.UUID, *, sponsorship_decided: bool | None
) -> None:
    async with SessionFactory() as db:
        db.add(
            Membership(
                group_id=home_id,
                user_id=user_id,
                role=Role.member,
                relationship=HouseholdRelationship.partner,
                permission_profile=PermissionProfile.standard_partner,
                family_sponsorship_decided=sponsorship_decided,
            )
        )
        await db.commit()


@pytest.mark.asyncio
async def test_multiple_homes_follow_existing_per_home_entitlement(themes_on: None) -> None:
    """Entitlement is resolved per (person, Home) and never spills between
    Homes. A person who owns a paid Home and also belongs to someone else's
    Home is entitled there only by legacy membership or explicit sponsorship."""
    async with (
        AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as person,
        AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as other,
    ):
        user_id, own_home = await _owner(person, "themes-multi", plan=SubscriptionPlan.family)
        other_id, paid_other = await _owner(other, "themes-other", plan=SubscriptionPlan.family)
        await _add_member(paid_other, user_id, sponsorship_decided=False)
        # Not sponsored in the other paid Home: locked there.
        assert (await _get(person, paid_other))["seasonal_themes_entitled"] is False
        # Chosen in their own Home; the entitlement does not carry into the
        # other Home, so it shows Classic there...
        assert (await _put(person, own_home, CHRISTMAS)).json()["effective_theme"] == "christmas"
        assert (await _get(person, paid_other))["effective_theme"] == "classic"
        assert (await _put(person, paid_other, {"selected_theme": "christmas"})).status_code == 403
        # ...switching Homes never clears the personal choice...
        async with SessionFactory() as db:
            kept = await db.scalar(
                select(UserThemePreference).where(UserThemePreference.user_id == user_id)
            )
            assert kept is not None and kept.selected_theme == "christmas"
        # ...and returning to the entitled Home restores it.
        assert (await _get(person, own_home))["effective_theme"] == "christmas"
        # An explicit sponsorship from that Home grants access there.
        async with SessionFactory() as db:
            db.add(
                HomeEntitlementGrant(
                    source_group_id=paid_other,
                    recipient_user_id=user_id,
                    entitlement_key="family",
                    granted_by_user_id=other_id,
                )
            )
            await db.commit()
        sponsored = await _get(person, paid_other)
        assert sponsored["seasonal_themes_entitled"] is True
        # The same personal choice applies in any Home that entitles the person.
        assert sponsored["effective_theme"] == "christmas"
        # A Home the person does not belong to reveals nothing: same as Free.
        stranger_home = (await _owner(other, "themes-stranger", plan=SubscriptionPlan.ultimate))[1]
        assert (await _get(person, stranger_home))["seasonal_themes_entitled"] is False
        assert (await _put(person, stranger_home, CHRISTMAS)).status_code == 403


@pytest.mark.asyncio
async def test_legacy_paid_home_members_keep_their_existing_access(themes_on: None) -> None:
    async with (
        AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as person,
        AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as owner,
    ):
        user_id = await _signed_in(person, "themes-legacy")
        _, home = await _owner(owner, "themes-legacy-owner", plan=SubscriptionPlan.ultimate)
        await _add_member(home, user_id, sponsorship_decided=None)
        assert (await _put(person, home, CHRISTMAS)).json()["effective_theme"] == "christmas"


@pytest.mark.asyncio
async def test_platform_disable_reverts_immediately_and_reset_prevents_revival(
    client: AsyncClient, themes_on: None
) -> None:
    _, home = await _owner(client, "themes-kill")
    await _put(client, home, CHRISTMAS)
    await _set_platform(feature=True, christmas=False)
    assert (await _get(client, home))["effective_theme"] == "classic"
    await _set_platform(feature=False, christmas=True)
    assert (await client.get(PATH, params={"home_id": str(home)})).status_code == 404
    await _set_platform(feature=True, christmas=True, reset_at=at(LONDON, 2026, 12, 10, 9, 30))
    assert (await _get(client, home))["effective_theme"] == "classic"


@pytest.mark.asyncio
async def test_invalid_payloads_are_rejected(client: AsyncClient, themes_on: None) -> None:
    _, home = await _owner(client, "themes-invalid")
    for payload in (
        {},
        {"home_id": str(home)},
        {"selected_theme": "halloween"},
        {"selected_theme": "<script>"},
        {"seasonal_themes_enabled": None},
        {"seasonal_themes_enabled": True, "user_id": str(uuid.uuid4())},
        {"seasonal_themes_enabled": "yes please"},
        {"seasonal_themes_enabled": True, "home_id": "not-a-uuid"},
    ):
        response = await unsafe(client, "PUT", PATH, json=payload)
        assert response.status_code == 422, (payload, response.text)
    assert (await client.get(PATH, params={"home_id": "nope"})).status_code == 422


@pytest.mark.asyncio
async def test_cookie_update_requires_csrf(client: AsyncClient, themes_on: None) -> None:
    _, home = await _owner(client, "themes-csrf")
    response = await client.put(PATH, json={"seasonal_themes_enabled": True, "home_id": str(home)})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_preferences_are_isolated_between_people(themes_on: None) -> None:
    async with (
        AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as first,
        AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as second,
    ):
        _, first_home = await _owner(first, "themes-a")
        second_id = await _signed_in(second, "themes-b")
        # The second person is a legacy member of the same paid Home.
        await _add_member(first_home, second_id, sponsorship_decided=None)
        await _put(first, first_home, CHRISTMAS)
        assert (await _get(first, first_home))["effective_theme"] == "christmas"
        theirs = await _get(second, first_home)
        assert (theirs["effective_theme"], theirs["seasonal_themes_enabled"]) == (
            "classic",
            False,
        )


@pytest.mark.asyncio
async def test_signing_out_ends_access_to_the_previous_accounts_theme(
    client: AsyncClient, themes_on: None
) -> None:
    _, home = await _owner(client, "themes-logout")
    await _put(client, home, CHRISTMAS)
    assert (await unsafe(client, "POST", "/api/v1/auth/logout", json={})).status_code in {200, 204}
    assert (await client.get(PATH, params={"home_id": str(home)})).status_code == 401
    # A different account on the same client starts from its own state, and
    # cannot read the previous account's Home context either.
    _, next_home = await _owner(client, "themes-next", plan=None)
    assert (await _get(client, next_home))["effective_theme"] == "classic"
    assert (await _get(client, home))["seasonal_themes_entitled"] is False


async def _child_session(client: AsyncClient) -> tuple[str, str, AsyncClient]:
    suffix = uuid.uuid4().hex[:10]
    group_id, membership_id, home_code = await _make_home_with_child(client, suffix)
    configured = await _configure_login(
        client, group_id, membership_id, enabled=True, username="kid", pin="4242"
    )
    assert configured.status_code == 200, configured.text
    child = await new_client()
    assert (await _child_login(child, home_code, "kid", "4242")).status_code == 200
    return group_id, membership_id, child


@pytest.mark.asyncio
async def test_managed_child_follows_existing_sponsorship_policy(
    client: AsyncClient, themes_on: None
) -> None:
    group_id, membership_id, child = await _child_session(client)
    home = uuid.UUID(group_id)
    try:
        # A managed child is created with family_sponsorship_decided=False, so
        # in a Family Home it has no seasonal-themes entitlement until a Home
        # Admin explicitly sponsors it (existing policy, not a new rule).
        unsponsored = await _get(child, home)
        assert unsponsored["seasonal_themes_entitled"] is False
        assert (await _put(child, home, CHRISTMAS)).status_code == 403
        members = await client.get(f"/api/v1/groups/{group_id}/members")
        child_user_id = next(
            row["user_id"] for row in members.json() if row["membership_id"] == membership_id
        )
        granted = await unsafe(
            client,
            "POST",
            f"/api/v1/groups/{group_id}/members/{child_user_id}/family-sponsorship",
            json={"confirmed": True, "reason": "Theme test"},
        )
        assert granted.status_code in {200, 201}, granted.text
        chosen = await _put(child, home, CHRISTMAS)
        assert chosen.status_code == 200, chosen.text
        assert chosen.json()["effective_theme"] == "christmas"
        # Still a child: Home administration remains refused.
        household = await child.get(f"/api/v1/groups/{group_id}/modules/management")
        assert household.status_code in {403, 404}
        assert (await child.get("/api/v1/users/me")).json()["principal_type"] == "managed_child"
    finally:
        await child.aclose()
    # Removing (anonymising) the child clears its theme preferences.
    async with SessionFactory() as db:
        membership = await db.get(Membership, uuid.UUID(membership_id))
        assert membership is not None
        child_user = membership.user_id
    removed = await unsafe(
        client,
        "DELETE",
        f"/api/v1/groups/{group_id}/children/{membership_id}",
        json={"confirmed": True, "reason": "Test cleanup"},
    )
    assert removed.status_code == 204, removed.text
    async with SessionFactory() as db:
        assert (
            await db.scalar(
                select(UserThemePreference).where(UserThemePreference.user_id == child_user)
            )
            is None
        )


@pytest.mark.asyncio
async def test_user_anonymisation_clears_theme_preferences(
    client: AsyncClient, themes_on: None
) -> None:
    from mykhaya.routers.platform import _apply_user_anonymise

    user_id, home = await _owner(client, "themes-anon")
    await _put(client, home, CHRISTMAS)
    async with SessionFactory() as db:
        user = await db.get(User, user_id)
        assert user is not None
        await _apply_user_anonymise(db, user)
        await db.commit()
        assert (
            await db.scalar(
                select(UserThemePreference).where(UserThemePreference.user_id == user_id)
            )
            is None
        )


@pytest.mark.asyncio
async def test_home_migration_carries_only_the_opt_in() -> None:
    from mykhaya.tools.home_migration import _without_theme_selection

    row = {
        "id": "x",
        "user_id": "u",
        "seasonal_themes_enabled": True,
        "selected_theme": "christmas",
        "selected_at": "2026-12-10T09:00:00+00:00",
        "selection_starts_on": "2026-12-01",
        "selection_ends_on": "2027-01-01",
        "selection_home_id": str(uuid.uuid4()),
    }
    assert _without_theme_selection(row) == {
        "id": "x",
        "user_id": "u",
        "seasonal_themes_enabled": True,
        "selected_theme": None,
        "selected_at": None,
        "selection_starts_on": None,
        "selection_ends_on": None,
        "selection_home_id": None,
    }


@pytest.mark.asyncio
async def test_no_home_override_can_be_written_for_app_themes(
    client: AsyncClient,
    admin_factory,  # noqa: F811
) -> None:
    _, home_id = await _owner(client, "themes-home")
    household = await unsafe(
        client,
        "PUT",
        f"/api/v1/groups/{home_id}/app_themes/household",
        json={"enabled": True, "confirmed": True, "reason": "Should be refused"},
    )
    assert household.status_code == 404
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("172.16.0.2", 44100)),
        base_url=ADMIN_ORIGIN,
        headers={"Origin": ADMIN_ORIGIN, "X-Forwarded-For": "127.0.0.1"},
    ) as admin:
        owner = await admin_factory(PlatformRole.owner)
        await admin_login(admin, owner)
        pcc = await admin_unsafe(
            admin,
            "PUT",
            f"/api/v1/platform/homes/{home_id}/feature-flags/app_themes",
            json={"enabled": True, "confirmed": True, "reason": "Should be refused"},
        )
        assert pcc.status_code == 409, pcc.text
        calendar = await admin_unsafe(
            admin,
            "PUT",
            f"/api/v1/platform/homes/{home_id}/feature-flags/calendar",
            json={"enabled": True, "confirmed": True, "reason": "Unchanged behaviour"},
        )
        assert calendar.status_code == 200, calendar.text
    async with SessionFactory() as db:
        assert (
            await db.scalar(
                select(FeatureOverride).where(
                    FeatureOverride.group_id == home_id,
                    FeatureOverride.feature_key == FeatureKey.app_themes,
                )
            )
            is None
        )
        await db.execute(delete(FeatureOverride).where(FeatureOverride.group_id == home_id))
        await db.commit()
