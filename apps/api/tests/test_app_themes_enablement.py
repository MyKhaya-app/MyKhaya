"""Seasonal themes enablement (ADR 0015 amendment, Owner 2026-12-08).

The global policy (User controlled / Enabled by default), the effective
seasonal themes switch, and PCC's one-time "Enable for all eligible users"
action with its per-person grants (migration 0139).

See docs/architecture/app-themes.md ("Seasonal themes enablement").
"""

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text, update
from test_app_themes import (
    LONDON,
    ORIGIN,
    PAID,
    _child_session,
    _get,
    _owner,
    _put,
    _set_plan,
    _set_platform,
)
from test_app_themes import client as client  # noqa: F401
from test_app_themes_activation import (
    AUTO,
    DEC_10,
    NEVER_SET,
    SEASON_2026,
    _preference,
    _set_activation,
    _states,
    chosen,
    state,
)
from test_app_themes_pcc import _audits, _restore_christmas, _signed_in_operator
from test_avatars import create_verified_user, unique_email
from test_home_migration import _rehearsal_package
from test_platform_subscriptions import admin_factory as admin_factory  # noqa: F401
from test_platform_subscriptions import unsafe as admin_unsafe
from test_support_tickets import unsafe

from mykhaya import themes
from mykhaya.config import get_settings
from mykhaya.db import SessionFactory
from mykhaya.main import app
from mykhaya.models import (
    PlatformRole,
    PlatformSession,
    PlatformSetting,
    SubscriptionPlan,
    User,
    UserSeasonalEnablementGrant,
    UserThemePreference,
)
from mykhaya.theme_admin import (
    ThemeAdminError,
    apply_enable_all,
    enablement_impact,
    set_enablement_mode,
)
from mykhaya.themes import (
    SEASONAL_ENABLEMENT_SETTING_KEY,
    USER_CONTROLLED,
    ActivationMode,
    ActivationSource,
    PreferenceState,
    SeasonalEnablementMode,
    SeasonalEnablementPolicy,
    SeasonalState,
    SeasonalSwitchSource,
    ThemeKey,
    effective_preference,
    evaluate,
    grant_may_apply,
    granted_action,
    parse_enablement_policy,
)
from mykhaya.tools.home_migration import (
    ENVIRONMENT_LOCAL_TABLES,
    TABLE_CLASSIFICATIONS,
    TABLE_ORDER,
    _canonical_payload,
    import_home,
    validate_schema_coverage,
)

ADMIN_ORIGIN = "http://admin.localhost:8080"
BASE = "/api/v1/platform/themes"
POLICY = f"{BASE}/seasonal-enablement"
IMPACT = f"{POLICY}/impact"
ENABLE_ALL = f"{POLICY}/enable-all"
REASON = "Seasonal themes enablement for testing"
ACTION = uuid.uuid4()
OTHER_ACTION = uuid.uuid4()
BEFORE = DEC_10 - timedelta(days=3)
DEFAULT_ON = SeasonalEnablementPolicy(SeasonalEnablementMode.enabled_by_default)
WITH_ACTION = SeasonalEnablementPolicy(
    SeasonalEnablementMode.enabled_by_default, ACTION, DEC_10 - timedelta(days=1), 1
)
OFF_BEFORE = PreferenceState(seasonal_themes_changed_at=BEFORE)
OFF_AFTER = PreferenceState(seasonal_themes_changed_at=DEC_10)
ON = PreferenceState(seasonal_themes_enabled=True, seasonal_themes_changed_at=BEFORE)


# --- Policy parsing: fails closed ---------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        None,
        "enabled_by_default",
        {},
        {"mode": "everyone"},
        {"mode": None},
        # An action can never exist under User controlled.
        {"mode": "user_controlled", "action_id": str(ACTION), "action_at": DEC_10.isoformat()},
    ],
)
def test_a_missing_or_invalid_policy_is_user_controlled(value: object) -> None:
    assert parse_enablement_policy(value) == USER_CONTROLLED


@pytest.mark.parametrize(
    "action",
    [
        {"action_id": "not-a-uuid", "action_at": DEC_10.isoformat()},
        {"action_id": str(ACTION), "action_at": "yesterday"},
        {"action_id": str(ACTION), "action_at": "2026-12-10T09:00:00"},  # naive
        {"action_id": str(ACTION)},
        {"action_at": DEC_10.isoformat()},
    ],
)
def test_a_malformed_action_is_no_action(action: dict[str, object]) -> None:
    policy = parse_enablement_policy({"mode": "enabled_by_default", **action})
    assert policy.mode == SeasonalEnablementMode.enabled_by_default
    assert policy.has_action is False


def test_a_stored_action_round_trips() -> None:
    policy = parse_enablement_policy(
        {
            "mode": "enabled_by_default",
            "action_id": str(ACTION),
            "action_at": DEC_10.isoformat(),
            "action_grants": 3,
        }
    )
    assert (policy.action_id, policy.action_at, policy.action_grants) == (ACTION, DEC_10, 3)
    assert policy.has_action


# --- Effective preference -------------------------------------------------------------


def _effective(
    stored: PreferenceState,
    policy: SeasonalEnablementPolicy,
    grant: uuid.UUID | None = None,
    entitled: bool = True,
) -> tuple[bool, SeasonalSwitchSource]:
    preference, source = effective_preference(stored, policy, grant, entitled)
    return preference.seasonal_themes_enabled, source


def test_user_controlled_preserves_existing_behaviour() -> None:
    assert _effective(NEVER_SET, USER_CONTROLLED) == (False, SeasonalSwitchSource.platform_default)
    assert _effective(OFF_BEFORE, USER_CONTROLLED) == (False, SeasonalSwitchSource.user)
    assert _effective(ON, USER_CONTROLLED) == (True, SeasonalSwitchSource.user)


def test_enabled_by_default_applies_only_to_people_who_never_set_it() -> None:
    assert _effective(NEVER_SET, DEFAULT_ON) == (True, SeasonalSwitchSource.platform_default)
    assert _effective(OFF_BEFORE, DEFAULT_ON) == (False, SeasonalSwitchSource.user)
    assert _effective(ON, DEFAULT_ON) == (True, SeasonalSwitchSource.user)
    # Only where the person is entitled in the active Home.
    assert _effective(NEVER_SET, DEFAULT_ON, entitled=False) == (
        False,
        SeasonalSwitchSource.platform_default,
    )


def test_the_action_overrides_only_an_earlier_switch_off_with_its_own_grant() -> None:
    assert _effective(OFF_BEFORE, WITH_ACTION, ACTION) == (
        True,
        SeasonalSwitchSource.administrative_enablement,
    )
    # No grant, another action's grant, a later decision, or no entitlement.
    assert _effective(OFF_BEFORE, WITH_ACTION, None) == (False, SeasonalSwitchSource.user)
    assert _effective(OFF_BEFORE, WITH_ACTION, OTHER_ACTION) == (False, SeasonalSwitchSource.user)
    assert _effective(OFF_AFTER, WITH_ACTION, ACTION) == (False, SeasonalSwitchSource.user)
    assert _effective(OFF_BEFORE, WITH_ACTION, ACTION, entitled=False) == (
        False,
        SeasonalSwitchSource.user,
    )
    # A switch-off exactly at the action instant was made before it.
    at_action = PreferenceState(seasonal_themes_changed_at=WITH_ACTION.action_at)
    assert _effective(at_action, WITH_ACTION, ACTION)[0] is True
    # Back to User controlled: no action, so the stored switch-off returns.
    assert _effective(OFF_BEFORE, USER_CONTROLLED, ACTION) == (False, SeasonalSwitchSource.user)
    # Never-set and explicit-on people are unaffected by the action.
    assert _effective(NEVER_SET, WITH_ACTION) == (True, SeasonalSwitchSource.platform_default)
    assert _effective(ON, WITH_ACTION) == (True, SeasonalSwitchSource.user)


def test_effective_resolution_never_changes_the_stored_state() -> None:
    preference, _ = effective_preference(OFF_BEFORE, WITH_ACTION, ACTION, True)
    assert OFF_BEFORE.seasonal_themes_enabled is False
    assert preference.seasonal_themes_changed_at == OFF_BEFORE.seasonal_themes_changed_at
    assert preference.selected_theme is None


@pytest.mark.asyncio
async def test_the_grant_lookup_is_skipped_unless_it_could_matter() -> None:
    class NoDatabase:
        async def scalar(self, *_: object) -> None:
            raise AssertionError("no grant query expected")

    for stored, policy in [
        (NEVER_SET, WITH_ACTION),
        (ON, WITH_ACTION),
        (OFF_AFTER, WITH_ACTION),
        (OFF_BEFORE, DEFAULT_ON),
        (OFF_BEFORE, USER_CONTROLLED),
    ]:
        assert not grant_may_apply(stored, policy)
        assert await granted_action(NoDatabase(), uuid.uuid4(), stored, policy) is None  # type: ignore[arg-type]
    assert grant_may_apply(OFF_BEFORE, WITH_ACTION)


# --- Evaluation: enabling never selects a theme ------------------------------------------


def _evaluate(
    stored: PreferenceState,
    policy: SeasonalEnablementPolicy,
    states: dict = AUTO,
    grant: uuid.UUID | None = None,
    seasonal: dict | None = None,
):
    preference, source = effective_preference(stored, policy, grant, PAID.entitled)
    return evaluate(preference, states, DEC_10, LONDON, PAID, seasonal, source)


def test_the_switch_reads_on_while_automatic_activation_shows_a_theme() -> None:
    """The presentation fix: never "off" over a theme that is on."""
    result = _evaluate(NEVER_SET, USER_CONTROLLED)
    assert (result.effective_theme, result.activation) == (
        ThemeKey.christmas,
        ActivationSource.automatic,
    )
    assert result.seasonal_themes_enabled is True
    assert result.seasonal_themes_source == SeasonalSwitchSource.platform_default
    # Manual: nothing shows, and the switch honestly reads off.
    manual = _evaluate(NEVER_SET, USER_CONTROLLED, state())
    assert (manual.effective_theme, manual.seasonal_themes_enabled) == (ThemeKey.classic, False)
    # An opt-out this season: Classic, and off.
    opted_out = {(ThemeKey.christmas, SEASON_2026): SeasonalState(opted_out_at=DEC_10)}
    result = _evaluate(NEVER_SET, USER_CONTROLLED, seasonal=opted_out)
    assert (result.effective_theme, result.seasonal_themes_enabled) == (ThemeKey.classic, False)
    # An explicit switch-off is still off (and Classic).
    off = _evaluate(OFF_BEFORE, USER_CONTROLLED)
    assert (off.effective_theme, off.seasonal_themes_enabled) == (ThemeKey.classic, False)


@pytest.mark.parametrize("mode", list(ActivationMode))
def test_enabling_never_selects_a_theme_by_itself(mode: ActivationMode) -> None:
    states = state(mode, None if mode == ActivationMode.manual else SEASON_2026)
    for stored, policy, grant in [
        (NEVER_SET, DEFAULT_ON, None),
        (OFF_BEFORE, WITH_ACTION, ACTION),
    ]:
        result = _evaluate(stored, policy, states, grant)
        assert result.seasonal_themes_enabled is True
        assert result.selected_theme is None
        expected = ThemeKey.christmas if mode == ActivationMode.automatic else ThemeKey.classic
        assert result.effective_theme == expected


def test_an_overridden_switch_off_gets_automatic_and_the_welcome_but_keeps_its_decisions() -> None:
    welcome_on = state(ActivationMode.automatic, SEASON_2026, welcome=True)
    result = _evaluate(OFF_BEFORE, WITH_ACTION, welcome_on, ACTION)
    assert (result.effective_theme, result.activation) == (
        ThemeKey.christmas,
        ActivationSource.automatic,
    )
    assert result.welcome is not None
    # An opt-out this season and an acknowledged welcome are kept.
    decided = {
        (ThemeKey.christmas, SEASON_2026): SeasonalState(opted_out_at=DEC_10, welcomed_at=DEC_10)
    }
    kept = _evaluate(OFF_BEFORE, WITH_ACTION, welcome_on, ACTION, decided)
    assert (kept.effective_theme, kept.welcome) == (ThemeKey.classic, None)
    acknowledged = {(ThemeKey.christmas, SEASON_2026): SeasonalState(welcomed_at=DEC_10)}
    seen = _evaluate(OFF_BEFORE, WITH_ACTION, welcome_on, ACTION, acknowledged)
    assert (seen.effective_theme, seen.welcome) == (ThemeKey.christmas, None)


def test_an_explicit_selection_is_unaffected_by_the_policy() -> None:
    for policy in (USER_CONTROLLED, DEFAULT_ON, WITH_ACTION):
        result = _evaluate(chosen(), policy)
        assert (result.selected_theme, result.activation) == (
            ThemeKey.christmas,
            ActivationSource.selection,
        )
        assert result.seasonal_themes_source == SeasonalSwitchSource.user


# --- Endpoints --------------------------------------------------------------------------


async def _reset_enablement() -> None:
    async with SessionFactory() as db:
        await db.execute(delete(UserSeasonalEnablementGrant))
        await db.execute(
            delete(PlatformSetting).where(PlatformSetting.key == SEASONAL_ENABLEMENT_SETTING_KEY)
        )
        await db.commit()


@pytest.fixture
async def season(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Feature and Christmas on, clock pinned to 10 December 2026 09:00
    London, Manual, and no enablement policy stored. Restores all of it."""
    monkeypatch.setattr(themes, "utc_now", lambda: DEC_10)
    await _reset_enablement()
    await _restore_christmas()
    await _set_platform(feature=True, christmas=True)
    await _set_activation()
    yield
    await _reset_enablement()
    await _set_activation()
    await _restore_christmas()
    await _set_platform(feature=False, christmas=False)


@pytest.fixture
async def admin() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("172.16.0.2", 44100)),
        base_url=ADMIN_ORIGIN,
        headers={"Origin": ADMIN_ORIGIN, "X-Forwarded-For": "127.0.0.1"},
    ) as value:
        yield value


class Person:
    """A signed-in consumer with their own session, Home and plan."""

    def __init__(self, client: AsyncClient, user_id: uuid.UUID, home: uuid.UUID) -> None:
        self.client = client
        self.user_id = user_id
        self.home = home

    async def get(self, home: uuid.UUID | None = None) -> dict:
        return await _get(self.client, home or self.home)

    async def put(self, body: dict, home: uuid.UUID | None = None):
        return await _put(self.client, home or self.home, body)

    async def switch(self, on: bool) -> None:
        response = await self.put({"seasonal_themes_enabled": on})
        assert response.status_code == 200, response.text


async def _person(
    prefix: str, plan: SubscriptionPlan | None = SubscriptionPlan.family
) -> AsyncIterator[Person]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as value:
        user_id, home = await _owner(value, prefix, plan)
        yield Person(value, user_id, home)


@pytest.fixture
async def people() -> AsyncIterator:
    """A factory of independent consumer sessions, closed afterwards."""
    opened: list = []

    async def make(prefix: str, plan: SubscriptionPlan | None = SubscriptionPlan.family):
        generator = _person(prefix, plan)
        opened.append(generator)
        return await anext(generator)

    yield make
    for generator in opened:
        await generator.aclose()


async def _snapshot() -> tuple[list[tuple], list[tuple]]:
    """Every preference and seasonal-state row, every column, including
    updated_at: proof that nothing wrote to them."""
    async with SessionFactory() as db:
        preferences = (
            await db.execute(text("SELECT * FROM user_theme_preferences ORDER BY id"))
        ).all()
        seasonal = (
            await db.execute(text("SELECT * FROM user_seasonal_theme_states ORDER BY id"))
        ).all()
    return [tuple(row) for row in preferences], [tuple(row) for row in seasonal]


async def _grants() -> dict[uuid.UUID, uuid.UUID]:
    async with SessionFactory() as db:
        rows = (await db.execute(select(UserSeasonalEnablementGrant))).scalars().all()
    return {row.user_id: row.action_id for row in rows}


async def _policy_row() -> PlatformSetting | None:
    async with SessionFactory() as db:
        return await db.scalar(
            select(PlatformSetting).where(PlatformSetting.key == SEASONAL_ENABLEMENT_SETTING_KEY)
        )


async def _set_mode(admin: AsyncClient, mode: str) -> dict:
    response = await admin_unsafe(
        admin, "PUT", POLICY, json={"mode": mode, "reason": REASON, "confirmed": True}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _impact(admin: AsyncClient) -> dict:
    response = await admin.get(IMPACT)
    assert response.status_code == 200, response.text
    return response.json()


async def _enable_all(admin: AsyncClient, expected: int | None = None):
    if expected is None:
        expected = (await _impact(admin))["eligible"]
    return await admin_unsafe(
        admin,
        "POST",
        ENABLE_ALL,
        json={"expected_eligible": expected, "reason": REASON, "confirmed": True},
    )


@pytest.mark.asyncio
async def test_with_no_stored_policy_behaviour_is_unchanged(season: None, people) -> None:
    person = await people("en-none")
    body = await person.get()
    assert (body["seasonal_themes_enabled"], body["seasonal_themes_source"]) == (
        False,
        "platform_default",
    )
    assert body["effective_theme"] == "classic"
    # Reading stores nothing: no preference row, no policy row.
    assert await _preference(person.user_id) is None
    assert await _policy_row() is None
    await person.switch(False)
    off = await person.get()
    assert (off["seasonal_themes_enabled"], off["seasonal_themes_source"]) == (False, "user")


@pytest.mark.asyncio
async def test_enabled_by_default_for_existing_and_future_people(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    existing = await people("en-existing")
    switched_off = await people("en-off")
    await switched_off.switch(False)
    free = await people("en-free", plan=None)
    await _signed_in_operator(admin, admin_factory)
    payload = await _set_mode(admin, "enabled_by_default")
    assert (payload["mode"], payload["action"], payload["action_available"]) == (
        "enabled_by_default",
        None,
        True,
    )
    future = await people("en-future")
    for person in (existing, future):
        body = await person.get()
        assert (body["seasonal_themes_enabled"], body["seasonal_themes_source"]) == (
            True,
            "platform_default",
        )
        # On, but nothing selected: Manual still decides.
        assert (body["selected_theme"], body["effective_theme"]) == (None, "classic")
        assert await _preference(person.user_id) is None
    # An explicit switch-off is respected; Free is unchanged.
    assert (await switched_off.get())["seasonal_themes_enabled"] is False
    free_body = await free.get()
    assert (free_body["seasonal_themes_enabled"], free_body["seasonal_themes_entitled"]) == (
        False,
        False,
    )
    # An upgrade makes the default apply at the next evaluation.
    await _set_plan(free.home, SubscriptionPlan.family)
    assert (await free.get())["seasonal_themes_enabled"] is True
    # Choosing a theme stores what the choice needs (the switch on), as the
    # person's own decision stamped by the server, so it outlives a return
    # to User controlled.
    choose = await existing.put({"selected_theme": "christmas"})
    assert choose.status_code == 200, choose.text
    stored = await _preference(existing.user_id)
    assert stored is not None
    assert (stored.seasonal_themes_enabled, stored.selected_theme) == (True, "christmas")
    assert stored.seasonal_themes_changed_at == DEC_10
    await _set_mode(admin, "user_controlled")
    body = await existing.get()
    assert (body["selected_theme"], body["effective_theme"], body["seasonal_themes_source"]) == (
        "christmas",
        "christmas",
        "user",
    )
    assert (await future.get())["seasonal_themes_enabled"] is False


@pytest.mark.asyncio
async def test_ordinary_saves_never_store_an_effective_switch(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    await _signed_in_operator(admin, admin_factory)
    await _set_mode(admin, "enabled_by_default")
    person = await people("en-saves")
    # A profile save is not a theme preference at all.
    profile = await unsafe(
        person.client,
        "PUT",
        "/api/v1/users/me/birthday",
        json={"birth_month": 12, "birth_day": 25, "birth_year": None},
    )
    assert profile.status_code == 200, profile.text
    assert await _preference(person.user_id) is None
    # Acknowledging the welcome and returning to Classic store no switch.
    for body in ({"welcome_acknowledged": "christmas"}, {"selected_theme": "classic"}):
        assert (await person.put(body)).status_code == 200
        stored = await _preference(person.user_id)
        assert stored is not None
        assert (stored.seasonal_themes_enabled, stored.seasonal_themes_changed_at) == (False, None)
    # An explicit switch action is stamped by the server.
    await person.switch(False)
    stored = await _preference(person.user_id)
    assert stored is not None and stored.seasonal_themes_changed_at == DEC_10


@pytest.mark.asyncio
async def test_enable_for_all_eligible_users_end_to_end(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    operator = await _signed_in_operator(admin, admin_factory)
    # Baseline of whatever earlier tests left in this database.
    baseline = await _impact(admin)
    eligible_off = await people("en-act-a")
    free_off = await people("en-act-free", plan=None)
    explicit_on = await people("en-act-on")
    never_set = await people("en-act-never")
    acknowledged = await people("en-act-ack")
    for person in (eligible_off, free_off, acknowledged):
        await person.switch(False)
    await explicit_on.switch(True)
    # A seasonal decision made before the action is kept by it.
    async with SessionFactory() as db:
        await themes.record_seasonal_decision(
            db, acknowledged.user_id, ThemeKey.christmas, SEASON_2026, welcomed_at=DEC_10
        )
        await db.commit()
    impact = await _impact(admin)
    assert impact["resolved"] is True
    assert impact["explicit_off"] - baseline["explicit_off"] == 3
    assert impact["eligible"] - baseline["eligible"] == 2
    assert impact["excluded"] - baseline["excluded"] == 1
    assert impact["eligible"] + impact["excluded"] == impact["explicit_off"]

    # Only while Enabled by default (refused and nothing stored before).
    refused = await _enable_all(admin, impact["eligible"])
    assert refused.status_code == 409
    assert await _policy_row() is None
    await _set_mode(admin, "enabled_by_default")

    before = await _snapshot()
    response = await _enable_all(admin, impact["eligible"])
    assert response.status_code == 200, response.text
    assert response.json()["action"]["people"] == impact["eligible"]
    assert await _snapshot() == before
    grants = await _grants()
    assert len(grants) == impact["eligible"]
    assert eligible_off.user_id in grants and acknowledged.user_id in grants
    assert free_off.user_id not in grants
    assert explicit_on.user_id not in grants and never_set.user_id not in grants

    body = await eligible_off.get()
    assert (body["seasonal_themes_enabled"], body["seasonal_themes_source"]) == (
        True,
        "administrative_enablement",
    )
    assert (body["effective_theme"], body["activation"], body["selected_theme"]) == (
        "christmas",
        "automatic",
        None,
    )
    assert body["welcome"] is not None
    # An acknowledged welcome is not repeated.
    assert (await acknowledged.get())["welcome"] is None
    # Not eligible at the time of the action: a later upgrade never
    # inherits it.
    await _set_plan(free_off.home, SubscriptionPlan.family)
    later = await free_off.get()
    assert (later["seasonal_themes_enabled"], later["effective_theme"]) == (False, "classic")
    # Never set and explicit on: unchanged sources.
    assert (await never_set.get())["seasonal_themes_source"] == "platform_default"
    assert (await explicit_on.get())["seasonal_themes_source"] == "user"

    # Anyone can switch off again, and that decision wins over the action,
    # even when stamped at the very instant of the action (clock pinned).
    await eligible_off.switch(False)
    stored = await _preference(eligible_off.user_id)
    action_at = datetime.fromisoformat(response.json()["action"]["applied_at"])
    assert stored is not None and stored.seasonal_themes_changed_at > action_at
    again = await eligible_off.get()
    assert (again["seasonal_themes_enabled"], again["effective_theme"]) == (False, "classic")

    [audit] = [
        row for row in await _audits(operator.id) if row.action.endswith("enable_all_applied")
    ]
    assert audit.reason == REASON
    assert audit.previous_values["mode"] == "enabled_by_default"
    assert audit.previous_values["action_id"] is None
    assert audit.new_values["reviewed_eligible"] == impact["eligible"]
    assert audit.new_values["people_enabled"] == impact["eligible"]
    assert audit.new_values["people_excluded"] == impact["excluded"]
    # Counts only: no identities anywhere in the audit payload.
    assert str(eligible_off.user_id) not in str(audit.new_values)
    assert str(eligible_off.user_id) not in str(audit.previous_values)
    assert audit.new_values["explicit_off"] == impact["explicit_off"]
    assert audit.new_values["action_id"] == str(grants[eligible_off.user_id])
    assert audit.new_values["superseded_grants_removed"] == 0


@pytest.mark.asyncio
async def test_repeated_actions_and_reversal(
    season: None,
    people,
    admin: AsyncClient,
    admin_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    person = await people("en-repeat")
    await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    first = await _enable_all(admin)
    assert first.status_code == 200, first.text
    first_action = (await _grants())[person.user_id]
    # Their switch-off after the first action is respected by it...
    await person.switch(False)
    assert (await person.get())["seasonal_themes_enabled"] is False
    # ...and only a new, separately authorised action, later in time,
    # overrides it.
    monkeypatch.setattr(themes, "utc_now", lambda: DEC_10 + timedelta(minutes=5))
    second = await _enable_all(admin)
    assert second.status_code == 200, second.text
    grants = await _grants()
    assert grants[person.user_id] != first_action
    assert set(grants.values()) == {grants[person.user_id]}  # superseded grants removed
    assert (await person.get())["seasonal_themes_source"] == "administrative_enablement"
    applied = [
        row for row in await _audits(operator.id) if row.action.endswith("enable_all_applied")
    ]
    assert len(applied) == 2
    assert applied[1].new_values["superseded_action_id"] == str(first_action)
    assert applied[1].new_values["superseded_grants_removed"] >= 1

    # Reversal: back to User controlled ends the action, removes its
    # grants, and restores every stored switch-off. Nothing else changes.
    before = await _snapshot()
    payload = await _set_mode(admin, "user_controlled")
    assert (payload["mode"], payload["action"], payload["action_available"]) == (
        "user_controlled",
        None,
        False,
    )
    assert await _grants() == {}
    assert await _snapshot() == before
    body = await person.get()
    assert (body["seasonal_themes_enabled"], body["seasonal_themes_source"]) == (False, "user")
    [reverted] = [
        row
        for row in await _audits(operator.id)
        if row.action.endswith("enablement_policy_updated")
        and row.new_values["mode"] == "user_controlled"
    ]
    assert reverted.new_values["action_cleared"] is True
    assert reverted.new_values["cleared_action_id"] == str(grants[person.user_id])
    assert reverted.new_values["grants_removed"] >= 1
    assert reverted.previous_values["action_id"] == str(grants[person.user_id])

    # Enabled by default again: the earlier action does not come back.
    payload = await _set_mode(admin, "enabled_by_default")
    assert payload["action"] is None
    assert (await person.get())["seasonal_themes_enabled"] is False


@pytest.mark.asyncio
async def test_a_subsequent_explicit_choice_survives_reversal(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    person = await people("en-choice")
    await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200
    # Under the action they choose Christmas: stored as their own choice.
    assert (await person.put({"selected_theme": "christmas"})).status_code == 200
    await _set_mode(admin, "user_controlled")
    body = await person.get()
    assert (body["selected_theme"], body["effective_theme"], body["seasonal_themes_source"]) == (
        "christmas",
        "christmas",
        "user",
    )


@pytest.mark.asyncio
async def test_entitlement_and_multiple_homes_after_the_action(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _set_activation(ActivationMode.automatic, SEASON_2026)
    await _signed_in_operator(admin, admin_factory)
    person = await people("en-homes")
    await person.switch(False)
    created = await unsafe(person.client, "POST", "/api/v1/groups", json={"name": "Free Home"})
    assert created.status_code == 201, created.text
    free_home = uuid.UUID(created.json()["id"])
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200
    # An ineligible Home shows the existing fallback; the grant is kept.
    in_free = await person.get(free_home)
    assert (in_free["seasonal_themes_enabled"], in_free["effective_theme"]) == (False, "classic")
    assert (await person.get())["effective_theme"] == "christmas"
    # Losing the entitlement: Classic and off; regaining it within the
    # action: the grant (eligible when the action ran) applies again.
    await _set_plan(person.home, SubscriptionPlan.free)
    lost = await person.get()
    assert (lost["seasonal_themes_enabled"], lost["effective_theme"]) == (False, "classic")
    await _set_plan(person.home, SubscriptionPlan.ultimate)
    regained = await person.get()
    assert (regained["seasonal_themes_source"], regained["effective_theme"]) == (
        "administrative_enablement",
        "christmas",
    )
    # Explicit selection-clearing on entitlement loss is unchanged.
    assert (await person.put({"selected_theme": "christmas"})).status_code == 200
    await _set_plan(person.home, SubscriptionPlan.free)
    await person.get()
    stored = await _preference(person.user_id)
    assert stored is not None and stored.selected_theme is None


@pytest.mark.asyncio
async def test_children_follow_sponsorship_at_the_time_of_the_action(
    season: None, client: AsyncClient, admin: AsyncClient, admin_factory
) -> None:
    group_id, membership_id, child = await _child_session(client)
    home = uuid.UUID(group_id)
    try:
        response = await _put(child, home, {"seasonal_themes_enabled": False})
        assert response.status_code == 200, response.text
        members = await client.get(f"/api/v1/groups/{group_id}/members")
        child_user = next(
            uuid.UUID(row["user_id"])
            for row in members.json()
            if row["membership_id"] == membership_id
        )
        await _signed_in_operator(admin, admin_factory)
        await _set_mode(admin, "enabled_by_default")
        assert (await _enable_all(admin)).status_code == 200
        # Unsponsored at the time of the action: never granted.
        assert child_user not in await _grants()
        granted = await unsafe(
            client,
            "POST",
            f"/api/v1/groups/{group_id}/members/{child_user}/family-sponsorship",
            json={"confirmed": True, "reason": "Enablement test"},
        )
        assert granted.status_code in {200, 201}, granted.text
        body = await _get(child, home)
        assert (body["seasonal_themes_entitled"], body["seasonal_themes_enabled"]) == (True, False)
        # Sponsored when a new action runs: included.
        assert (await _enable_all(admin)).status_code == 200
        assert child_user in await _grants()
        assert (await _get(child, home))["seasonal_themes_source"] == "administrative_enablement"
    finally:
        await child.aclose()


@pytest.mark.asyncio
async def test_a_changed_population_is_refused_and_nothing_is_applied(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    await _set_mode(admin, "enabled_by_default")
    reviewed = (await _impact(admin))["eligible"]
    newcomer = await people("en-race")
    await newcomer.switch(False)
    response = await _enable_all(admin, reviewed)
    assert response.status_code == 409
    assert "Review the impact again" in response.text
    assert await _grants() == {}
    row = await _policy_row()
    assert row is not None and row.value["action_id"] is None
    assert not [row for row in await _audits(operator.id) if "enable_all" in row.action]


@pytest.mark.asyncio
async def test_a_failure_while_granting_rolls_everything_back(
    season: None, people, admin: AsyncClient, admin_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    person = await people("en-fail")
    await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200
    previous = await _grants()
    before = (await _policy_row()).value  # type: ignore[union-attr]

    from mykhaya import theme_admin

    real = theme_admin.uuid7
    calls = {"count": 0}

    def broken() -> uuid.UUID:
        # The policy row's id is allocated first; the action's own id comes
        # after the earlier grants have been deleted. Fail there.
        calls["count"] += 1
        if calls["count"] > 1:
            raise RuntimeError("simulated failure while granting")
        return real()

    monkeypatch.setattr(theme_admin, "uuid7", broken)
    with pytest.raises(RuntimeError):
        await _enable_all(admin)
    # The earlier action is still the current one, complete and unchanged.
    assert await _grants() == previous
    assert (await _policy_row()).value == before  # type: ignore[union-attr]
    assert len([r for r in await _audits(operator.id) if "enable_all" in r.action]) == 1


# --- PCC security ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pcc_controls_need_an_operator_recent_auth_a_reason_and_confirmation(
    season: None, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory, PlatformRole.support)
    listing = await admin.get(BASE)
    assert listing.status_code == 200
    assert listing.json()["seasonal_enablement"]["mode"] == "user_controlled"
    assert listing.json()["can_manage"] is False
    assert (await admin.get(IMPACT)).status_code == 403
    for method, path, body in [
        ("PUT", POLICY, {"mode": "enabled_by_default"}),
        ("POST", ENABLE_ALL, {"expected_eligible": 0}),
    ]:
        response = await admin_unsafe(
            admin, method, path, json={**body, "reason": REASON, "confirmed": True}
        )
        assert response.status_code == 403
    assert await _policy_row() is None

    operator = await _signed_in_operator(admin, admin_factory, PlatformRole.administrator)
    for body in (
        {"mode": "enabled_by_default", "reason": "short", "confirmed": True},
        {"mode": "enabled_by_default", "reason": REASON},
        {"mode": "everyone", "reason": REASON, "confirmed": True},
        {"mode": "enabled_by_default", "reason": REASON, "confirmed": True, "extra": 1},
    ):
        assert (await admin_unsafe(admin, "PUT", POLICY, json=body)).status_code == 422
    for body in (
        {"expected_eligible": -1, "reason": REASON, "confirmed": True},
        {"reason": REASON, "confirmed": True},
        {"expected_eligible": 0, "reason": REASON},
    ):
        assert (await admin_unsafe(admin, "POST", ENABLE_ALL, json=body)).status_code == 422
    no_csrf = await admin.put(
        POLICY, json={"mode": "enabled_by_default", "reason": REASON, "confirmed": True}
    )
    assert no_csrf.status_code == 403
    # No-op: refused, nothing stored, nothing audited.
    noop = await admin_unsafe(
        admin, "PUT", POLICY, json={"mode": "user_controlled", "reason": REASON, "confirmed": True}
    )
    assert noop.status_code == 409
    assert await _policy_row() is None
    async with SessionFactory() as db:
        await db.execute(
            update(PlatformSession)
            .where(PlatformSession.administrator_id == operator.id)
            .values(authenticated_at=datetime.now(UTC) - timedelta(hours=2))
        )
        await db.commit()
    stale = await admin_unsafe(
        admin,
        "PUT",
        POLICY,
        json={"mode": "enabled_by_default", "reason": REASON, "confirmed": True},
    )
    assert stale.status_code == 403
    assert "Recent administrator authentication" in stale.text
    assert await _policy_row() is None
    assert await _audits(operator.id) == []


@pytest.mark.asyncio
async def test_the_generic_settings_endpoint_cannot_touch_the_policy(
    season: None, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    await _set_mode(admin, "enabled_by_default")
    generic = await admin_unsafe(
        admin,
        "PUT",
        f"/api/v1/platform/settings/{SEASONAL_ENABLEMENT_SETTING_KEY}",
        json={"value": "user_controlled", "reason": REASON, "confirmed": True},
    )
    assert generic.status_code == 422
    listing = await admin.get("/api/v1/platform/settings")
    assert listing.status_code == 200
    assert SEASONAL_ENABLEMENT_SETTING_KEY not in listing.text
    row = await _policy_row()
    assert row is not None and row.value["mode"] == "enabled_by_default"


@pytest.mark.asyncio
async def test_the_controls_are_not_reachable_from_the_consumer_host(season: None) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("127.0.0.1", 44001)),
        base_url="http://localhost:8080",
        cookies={"mk_session": "household-session", "mk_admin_session": "invented"},
    ) as consumer:
        assert (await consumer.get(IMPACT)).status_code == 404
        assert (await consumer.put(POLICY, json={})).status_code == 404


# --- Concurrency ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_first_policy_writes_create_one_row(season: None, admin_factory) -> None:
    operator = await admin_factory(PlatformRole.owner)

    async def attempt() -> str:
        async with SessionFactory() as db:
            try:
                await set_enablement_mode(
                    db, SeasonalEnablementMode.enabled_by_default, operator.id
                )
            except ThemeAdminError as exc:
                await db.rollback()
                return f"refused {exc.status}"
            await asyncio.sleep(0.2)  # hold the lock while the other waits
            await db.commit()
            return "applied"

    results = sorted(await asyncio.gather(attempt(), attempt()))
    assert results == ["applied", "refused 409"]
    async with SessionFactory() as db:
        rows = (
            await db.scalars(
                select(PlatformSetting).where(
                    PlatformSetting.key == SEASONAL_ENABLEMENT_SETTING_KEY
                )
            )
        ).all()
    assert len(rows) == 1 and rows[0].value["mode"] == "enabled_by_default"


@pytest.mark.asyncio
async def test_concurrent_actions_apply_one_after_the_other(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    person = await people("en-concurrent")
    await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    expected = (await _impact(admin))["eligible"]

    async def act():
        async with SessionFactory() as db:
            action = await apply_enable_all(db, operator.id, expected)
            await asyncio.sleep(0.2)
            await db.commit()
            return action.policy.action_id

    first, second = await asyncio.gather(act(), act())
    assert first != second
    grants = await _grants()
    # Exactly one complete population, belonging to the action that ran last.
    assert len(grants) == expected
    assert len(set(grants.values())) == 1
    row = await _policy_row()
    assert row is not None and uuid.UUID(row.value["action_id"]) in {first, second}
    assert set(grants.values()) == {uuid.UUID(row.value["action_id"])}


@pytest.mark.asyncio
async def test_a_consumer_update_in_flight_finishes_before_the_action_reads_it(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    person = await people("en-inflight")
    await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    reviewed = (await _impact(admin))["eligible"]
    async with SessionFactory() as consumer:
        row = await consumer.scalar(
            select(UserThemePreference)
            .where(UserThemePreference.user_id == person.user_id)
            .with_for_update()
        )
        assert row is not None
        row.seasonal_themes_enabled = True
        row.seasonal_themes_changed_at = DEC_10
        await consumer.flush()

        async def act():
            async with SessionFactory() as db:
                try:
                    action = await apply_enable_all(db, operator.id, reviewed - 1)
                except ThemeAdminError:
                    await db.rollback()
                    raise
                await db.commit()
                return action

        task = asyncio.create_task(act())
        await asyncio.sleep(0.5)
        assert not task.done()  # waiting for the consumer's row
        await consumer.commit()
    action = await task
    # Their switch-on was committed first: they are not part of the action.
    assert action.granted == reviewed - 1
    assert person.user_id not in await _grants()


@pytest.mark.asyncio
async def test_policy_reversal_alongside_a_consumer_update(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    person = await people("en-revert-race")
    await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200

    async def revert() -> None:
        async with SessionFactory() as db:
            await set_enablement_mode(db, SeasonalEnablementMode.user_controlled, operator.id)
            await asyncio.sleep(0.2)
            await db.commit()

    acknowledge = person.put({"welcome_acknowledged": "christmas"})
    results = await asyncio.gather(revert(), acknowledge)
    assert results[1].status_code == 200
    assert await _grants() == {}
    stored = await _preference(person.user_id)
    assert stored is not None
    assert (stored.seasonal_themes_enabled, stored.seasonal_themes_changed_at) == (False, DEC_10)
    assert (await person.get())["seasonal_themes_enabled"] is False


# --- Account lifecycle ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_anonymisation_and_deletion_remove_grants_only(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    from mykhaya.routers.platform import _apply_user_anonymise

    await _signed_in_operator(admin, admin_factory)
    anonymised = await people("en-anon")
    kept = await people("en-kept")
    for person in (anonymised, kept):
        await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200
    grants = await _grants()
    assert {anonymised.user_id, kept.user_id} <= set(grants)
    # An account with no Home of its own, so it can be deleted outright.
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as other:
        deleted = await create_verified_user(other, unique_email("en-delete"), "Deleted")
    async with SessionFactory() as db:
        db.add(UserSeasonalEnablementGrant(user_id=deleted, action_id=grants[kept.user_id]))
        await db.commit()
    assert deleted in await _grants()
    async with SessionFactory() as db:
        user = await db.get(User, anonymised.user_id)
        assert user is not None
        await _apply_user_anonymise(db, user)
        await db.commit()
        # Account deletion cascades (ON DELETE CASCADE).
        await db.execute(delete(User).where(User.id == deleted))
        await db.commit()
    grants = await _grants()
    assert anonymised.user_id not in grants and deleted not in grants
    assert kept.user_id in grants
    assert await _preference(anonymised.user_id) is None
    assert await _states(anonymised.user_id) == []


@pytest.mark.asyncio
async def test_a_grant_needs_an_existing_person() -> None:
    from sqlalchemy.exc import IntegrityError

    async with SessionFactory() as db:
        db.add(UserSeasonalEnablementGrant(user_id=uuid.uuid4(), action_id=ACTION))
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()


# --- Home Migration -------------------------------------------------------------------


def test_home_migration_never_carries_grants_or_the_policy() -> None:
    validate_schema_coverage()
    assert TABLE_CLASSIFICATIONS["user_seasonal_enablement_grants"] == "ENVIRONMENT_LOCAL"
    assert "user_seasonal_enablement_grants" in ENVIRONMENT_LOCAL_TABLES
    assert "user_seasonal_enablement_grants" not in TABLE_ORDER
    # The policy lives in platform_settings, which is never transferred.
    assert TABLE_CLASSIFICATIONS["platform_settings"] == "FORBIDDEN"
    # Theme preferences still migrate exactly as before.
    assert TABLE_CLASSIFICATIONS["user_theme_preferences"] == "MIGRATE"


@pytest.mark.asyncio
async def test_an_imported_person_never_inherits_an_earlier_action(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    existing = await people("en-target")
    await existing.switch(False)
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200
    target_grants = await _grants()
    assert existing.user_id in target_grants

    # A person switched seasonal themes off in the source long ago (their
    # migrated timestamps predate the target's action).
    email = unique_email("en-imported")
    package = _rehearsal_package(email)
    source_user = package["members"][0]["id"]
    long_ago = (DEC_10 - timedelta(days=200)).isoformat()
    package["members"][0]["created_at"] = long_ago
    package["data"]["user_theme_preferences"] = [
        {
            "id": str(uuid.uuid4()),
            "user_id": source_user,
            "seasonal_themes_enabled": False,
            "seasonal_themes_changed_at": long_ago,
            "created_at": long_ago,
            "updated_at": long_ago,
        }
    ]
    package["manifest"]["record_counts"]["user_theme_preferences"] = 1
    package["integrity_sha256"] = hashlib.sha256(_canonical_payload(package)).hexdigest()
    settings = get_settings().model_copy(update={"environment": "production"})
    report = await import_home(
        package, settings, dry_run=False, target_environment="production", confirm=True
    )
    assert report["status"] == "IMPORTED", report
    target_home = uuid.UUID(report["target_home_id"])
    await _set_plan(target_home, SubscriptionPlan.family)
    async with SessionFactory() as db:
        imported = await db.scalar(select(User.id).where(User.email == email))
        assert imported is not None
        row = await db.scalar(
            select(UserThemePreference).where(UserThemePreference.user_id == imported)
        )
        assert row is not None and row.seasonal_themes_changed_at is not None
        # The timestamps that a timestamp-only rule would have trusted.
        assert row.seasonal_themes_changed_at < datetime.fromisoformat(
            (await _policy_row()).value["action_at"]  # type: ignore[union-attr]
        )
    # No grant, so their own switch-off stands in the target.
    assert imported not in await _grants()
    async with SessionFactory() as db:
        policy = await themes.load_enablement_policy(db)
        preference = themes._preference_state(row)
        grant = await granted_action(db, imported, preference, policy)
    effective, source = effective_preference(preference, policy, grant, True)
    assert (effective.seasonal_themes_enabled, source) == (False, SeasonalSwitchSource.user)
    # The existing target person's grant is untouched by the import.
    assert await _grants() == target_grants


@pytest.mark.asyncio
async def test_a_package_carrying_grants_is_refused() -> None:
    from mykhaya.tools.home_migration import MigrationError, validate_package

    package = _rehearsal_package(unique_email("en-grant-package"))
    package["data"]["user_seasonal_enablement_grants"] = [
        {"id": str(uuid.uuid4()), "user_id": package["members"][0]["id"], "action_id": str(ACTION)}
    ]
    package["integrity_sha256"] = hashlib.sha256(_canonical_payload(package)).hexdigest()
    with pytest.raises(MigrationError):
        validate_package(package)


# --- Performance ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_grant_lookup_uses_the_unique_user_index() -> None:
    async with SessionFactory() as db:
        await db.execute(text("SET LOCAL enable_seqscan = off"))
        plan = (
            (
                await db.execute(
                    text(
                        "EXPLAIN SELECT action_id FROM user_seasonal_enablement_grants "
                        "WHERE user_id = :user_id"
                    ),
                    {"user_id": uuid.uuid4()},
                )
            )
            .scalars()
            .all()
        )
        await db.rollback()
    joined = "\n".join(plan)
    assert "uq_user_seasonal_enablement_grants_user_id" in joined, joined


@pytest.mark.asyncio
async def test_the_impact_review_reports_rather_than_estimates_above_the_limit(
    season: None, people, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mykhaya import theme_admin

    person = await people("en-limit")
    await person.switch(False)
    monkeypatch.setattr(theme_admin, "MAX_ENABLEMENT_POPULATION", 0)
    async with SessionFactory() as db:
        impact = await enablement_impact(db)
        assert impact.explicit_off >= 1
        assert (impact.resolved, impact.eligible, impact.excluded) == (False, None, None)
        # And the action refuses rather than applying part of the population.
        await set_enablement_mode(db, SeasonalEnablementMode.enabled_by_default, None)  # type: ignore[arg-type]
        with pytest.raises(ThemeAdminError, match="cannot be resolved"):
            await apply_enable_all(db, None, 0)  # type: ignore[arg-type]
        await db.rollback()


@pytest.mark.asyncio
async def test_seasonal_state_records_are_never_touched_by_the_controls(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _set_activation(ActivationMode.automatic, SEASON_2026)
    await _signed_in_operator(admin, admin_factory)
    person = await people("en-states")
    await person.switch(False)
    async with SessionFactory() as db:
        await themes.record_seasonal_decision(
            db, person.user_id, ThemeKey.christmas, SEASON_2026, opted_out_at=DEC_10
        )
        await db.commit()
    before = await _states(person.user_id)
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200
    await _set_mode(admin, "user_controlled")
    after = await _states(person.user_id)
    assert [(s.id, s.opted_out_at, s.welcomed_at, s.updated_at) for s in after] == [
        (s.id, s.opted_out_at, s.welcomed_at, s.updated_at) for s in before
    ]
    assert len(after) == 1 and after[0].opted_out_at == DEC_10


@pytest.mark.asyncio
async def test_a_same_count_swap_is_recalculated_and_only_eligible_people_are_granted(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    """The review binds the count, not the individuals: the population is
    worked out again when the action runs, so every recipient is eligible at
    that moment, and the audit records the result of the run."""
    operator = await _signed_in_operator(admin, admin_factory)
    leaving = await people("en-swap-leaving")
    joining = await people("en-swap-joining", plan=None)
    for person in (leaving, joining):
        await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    reviewed = (await _impact(admin))["eligible"]
    # Between review and confirmation: one loses entitlement, one gains it.
    await _set_plan(leaving.home, SubscriptionPlan.free)
    await _set_plan(joining.home, SubscriptionPlan.family)
    response = await _enable_all(admin, reviewed)
    assert response.status_code == 200, response.text
    grants = await _grants()
    assert joining.user_id in grants
    assert leaving.user_id not in grants
    assert len(grants) == reviewed
    [audit] = [r for r in await _audits(operator.id) if r.action.endswith("enable_all_applied")]
    assert audit.new_values["people_enabled"] == reviewed == len(grants)
    assert audit.new_values["reviewed_eligible"] == reviewed


@pytest.mark.asyncio
async def test_above_the_limit_the_action_changes_nothing_and_consumers_are_unaffected(
    season: None,
    people,
    admin: AsyncClient,
    admin_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mykhaya import theme_admin

    await _set_activation(ActivationMode.automatic, SEASON_2026)
    operator = await _signed_in_operator(admin, admin_factory)
    person = await people("en-limit-http")
    await person.switch(False)
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200
    grants_before = await _grants()
    policy_before = (await _policy_row()).value  # type: ignore[union-attr]
    snapshot_before = await _snapshot()

    monkeypatch.setattr(theme_admin, "MAX_ENABLEMENT_POPULATION", 0)
    impact = await _impact(admin)
    assert (impact["resolved"], impact["eligible"], impact["excluded"]) == (False, None, None)
    refused = await _enable_all(admin, 0)
    assert refused.status_code == 409
    assert "cannot be resolved in one action" in refused.text
    # Fails closed: the current action, its grants, every preference row and
    # the audit trail are exactly as before.
    assert await _grants() == grants_before
    assert (await _policy_row()).value == policy_before  # type: ignore[union-attr]
    assert await _snapshot() == snapshot_before
    assert len([r for r in await _audits(operator.id) if "enable_all" in r.action]) == 1
    # Consumer evaluation never consults the limit.
    body = await person.get()
    assert (body["seasonal_themes_source"], body["effective_theme"]) == (
        "administrative_enablement",
        "christmas",
    )


@pytest.mark.asyncio
async def test_choosing_a_theme_records_turning_the_switch_on_as_an_explicit_decision(
    season: None,
    people,
    admin: AsyncClient,
    admin_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Choosing a seasonal theme that turns a stored "off" into "on" is the
    person's decision: stamped by the server, after the current action. A
    choice with the switch already stored on leaves the stamp alone, and
    nothing else (reading, welcomes, Classic, Home switches) stamps it."""
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    await _signed_in_operator(admin, admin_factory)
    granted = await people("en-stamp-granted")
    await granted.switch(False)
    switched_off_at = (await _preference(granted.user_id)).seasonal_themes_changed_at  # type: ignore[union-attr]
    await _set_mode(admin, "enabled_by_default")
    action = await _enable_all(admin)
    assert action.status_code == 200, action.text
    action_at = datetime.fromisoformat(action.json()["action"]["applied_at"])

    # Nothing but the person's own change moves the stamp.
    created = await unsafe(granted.client, "POST", "/api/v1/groups", json={"name": "Other"})
    other_home = uuid.UUID(created.json()["id"])
    for step in (
        granted.get(),
        granted.get(other_home),
        granted.put({"welcome_acknowledged": "christmas"}),
    ):
        await step
    stored = await _preference(granted.user_id)
    assert stored is not None
    assert (stored.seasonal_themes_enabled, stored.seasonal_themes_changed_at) == (
        False,
        switched_off_at,
    )

    # Under the action (clock pinned at the action instant): choosing turns
    # the stored switch on, stamped strictly after the action.
    assert (await granted.put({"selected_theme": "christmas"})).status_code == 200
    stored = await _preference(granted.user_id)
    assert stored is not None and stored.seasonal_themes_enabled is True
    assert stored.seasonal_themes_changed_at is not None
    assert stored.seasonal_themes_changed_at > action_at
    first_stamp = stored.seasonal_themes_changed_at
    assert (await granted.get())["seasonal_themes_source"] == "user"

    # A later choice with the switch already stored on leaves it alone, as
    # does returning to Classic.
    monkeypatch.setattr(themes, "utc_now", lambda: DEC_10 + timedelta(hours=1))
    assert (await granted.put({"selected_theme": "classic"})).status_code == 200
    assert (await granted.put({"selected_theme": "christmas"})).status_code == 200
    stored = await _preference(granted.user_id)
    assert stored is not None and stored.seasonal_themes_changed_at == first_stamp

    # Reversal keeps their decision; a new action never counts them.
    await _set_mode(admin, "user_controlled")
    body = await granted.get()
    assert (body["seasonal_themes_enabled"], body["seasonal_themes_source"]) == (True, "user")
    await _set_mode(admin, "enabled_by_default")
    assert (await _enable_all(admin)).status_code == 200
    assert granted.user_id not in await _grants()


def test_home_migration_carries_a_stamped_choice_unchanged() -> None:
    from mykhaya.tools.home_migration import _with_switch_provenance, _without_theme_selection

    stamped = {
        "id": "x",
        "user_id": "u",
        "seasonal_themes_enabled": True,
        "seasonal_themes_changed_at": "2026-12-10T09:00:00.000001+00:00",
        "selected_theme": "christmas",
        "selected_at": "2026-12-10T09:00:00+00:00",
        "updated_at": "2026-12-10T09:00:00+00:00",
    }
    exported = _with_switch_provenance(_without_theme_selection(stamped))
    # Only the selection is dropped; the person's on, and when they set it,
    # travel exactly, so the target reads it as their own decision.
    assert exported["seasonal_themes_enabled"] is True
    assert exported["seasonal_themes_changed_at"] == stamped["seasonal_themes_changed_at"]
    assert exported["selected_theme"] is None
    preference = PreferenceState(seasonal_themes_enabled=True, seasonal_themes_changed_at=DEC_10)
    assert effective_preference(preference, USER_CONTROLLED, None, True)[1] == (
        SeasonalSwitchSource.user
    )
