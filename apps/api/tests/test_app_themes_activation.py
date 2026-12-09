"""Seasonal theme activation modes and the seasonal welcome (ADR 0015
amendment, Owner 2026-12-07): Manual (default), Invite and Automatic, scoped
to one seasonal occurrence, with per-person opt-outs and welcome
acknowledgements.

See docs/architecture/app-themes.md ("Activation modes").
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from test_app_themes import (
    AUCKLAND,
    CHRISTMAS,
    CHRISTMAS_WINDOW,
    LONDON,
    PAID,
    _child_session,
    _get,
    _owner,
    _put,
    _set_plan,
    _set_platform,
    at,
)
from test_app_themes import client as client  # noqa: F401
from test_app_themes_pcc import _audits, _restore_christmas, _signed_in_operator
from test_platform_subscriptions import admin_factory as admin_factory  # noqa: F401
from test_platform_subscriptions import unsafe as admin_unsafe
from test_support_tickets import PASSWORD, unsafe

from mykhaya import themes
from mykhaya.db import SessionFactory
from mykhaya.main import app
from mykhaya.models import (
    PlatformRole,
    PlatformTheme,
    SubscriptionPlan,
    User,
    UserSeasonalThemeState,
    UserThemePreference,
)
from mykhaya.notifications.default_templates import TEMPLATES
from mykhaya.theme_admin import activation_status
from mykhaya.themes import (
    NOT_ENTITLED,
    ActivationMode,
    ActivationSource,
    EntitlementContext,
    PreferenceState,
    SeasonalState,
    SeasonalSwitchSource,
    ThemeKey,
    ThemeState,
    effective_activation_mode,
    evaluate,
    next_season_of,
    season_of,
)

ADMIN_ORIGIN = "http://admin.localhost:8080"
SEASON_2026 = date(2026, 12, 1)
SEASON_2025 = date(2025, 12, 1)
DEC_10 = at(LONDON, 2026, 12, 10, 9)
REASON = "Seasonal activation change for testing"


def state(
    mode: ActivationMode = ActivationMode.manual,
    season: date | None = None,
    *,
    enabled: bool = True,
    welcome: bool = False,
) -> dict[ThemeKey, ThemeState]:
    return {
        ThemeKey.christmas: ThemeState(
            enabled=enabled,
            windows=(CHRISTMAS_WINDOW,),
            activation_mode=mode,
            activation_season_starts_on=season,
            welcome_enabled=welcome,
        )
    }


AUTO = state(ActivationMode.automatic, SEASON_2026)
INVITE = state(ActivationMode.invite, SEASON_2026)
NEVER_SET = PreferenceState()
EXPLICIT_OFF = PreferenceState(seasonal_themes_changed_at=DEC_10 - timedelta(days=30))


def chosen(now: datetime = DEC_10) -> PreferenceState:
    return PreferenceState(
        seasonal_themes_enabled=True,
        selected_theme="christmas",
        selected_at=now - timedelta(hours=1),
        selection_starts_on=SEASON_2026,
        selection_ends_on=date(2027, 1, 1),
        selection_home_id=PAID.home_id,
        seasonal_themes_changed_at=now - timedelta(hours=1),
    )


# --- Seasons and the mode in force ----------------------------------------------------


def test_a_season_is_the_permitted_occurrence_and_each_year_is_new() -> None:
    assert season_of(ThemeKey.christmas, date(2026, 12, 10)) == SEASON_2026
    assert season_of(ThemeKey.christmas, date(2026, 12, 31)) == SEASON_2026
    assert season_of(ThemeKey.christmas, date(2027, 1, 1)) is None
    assert season_of(ThemeKey.christmas, date(2027, 12, 1)) == date(2027, 12, 1)
    assert season_of(ThemeKey.classic, date(2026, 12, 10)) is None
    assert next_season_of(ThemeKey.christmas, date(2026, 7, 1)) == SEASON_2026
    assert next_season_of(ThemeKey.christmas, date(2027, 1, 1)) == date(2027, 12, 1)


def test_activation_holds_only_for_its_authorised_season() -> None:
    authorised = AUTO[ThemeKey.christmas]
    assert (
        effective_activation_mode(ThemeKey.christmas, authorised, date(2026, 12, 10))
        == ActivationMode.automatic
    )
    # The season ended: Manual, with nothing having to run at that moment
    # (the platform may have been offline at midnight).
    assert (
        effective_activation_mode(ThemeKey.christmas, authorised, date(2027, 1, 1))
        == ActivationMode.manual
    )
    # Next year is a new season and needs a new PCC decision.
    assert (
        effective_activation_mode(ThemeKey.christmas, authorised, date(2027, 12, 5))
        == ActivationMode.manual
    )
    assert (
        effective_activation_mode(ThemeKey.christmas, None, date(2026, 12, 10))
        == ActivationMode.manual
    )


# --- Precedence ---------------------------------------------------------------------


def test_manual_remains_the_default_and_never_activates_anything() -> None:
    result = evaluate(NEVER_SET, state(), DEC_10, LONDON, PAID)
    assert result.effective_theme == ThemeKey.classic
    assert result.activation is None
    assert result.welcome is None


def test_automatic_applies_without_storing_or_overwriting_a_choice() -> None:
    result = evaluate(NEVER_SET, AUTO, DEC_10, LONDON, PAID)
    assert result.effective_theme == ThemeKey.christmas
    assert result.activation == ActivationSource.automatic
    # Nothing is chosen on the person's behalf. The switch is reported as it
    # is in effect (on, by the platform default, while the theme shows: the
    # app never says "off" over a theme that is on); the stored switch is
    # untouched (test_automatic_activation_opt_out_and_manual_return).
    assert result.selected_theme is None
    assert result.seasonal_themes_enabled is True
    assert result.seasonal_themes_source == SeasonalSwitchSource.platform_default


def test_an_explicit_choice_still_wins_and_is_reported_as_the_persons() -> None:
    result = evaluate(chosen(), AUTO, DEC_10, LONDON, PAID)
    assert result.effective_theme == ThemeKey.christmas
    assert result.activation == ActivationSource.selection
    assert result.selected_theme == ThemeKey.christmas


def test_switching_seasonal_themes_off_is_always_respected() -> None:
    result = evaluate(EXPLICIT_OFF, AUTO, DEC_10, LONDON, PAID)
    assert result.effective_theme == ThemeKey.classic
    assert result.welcome is None
    invite = evaluate(EXPLICIT_OFF, state(ActivationMode.invite, SEASON_2026), DEC_10, LONDON, PAID)
    assert invite.welcome is None
    # A switch never set (no explicit decision) is not an opt-out.
    assert evaluate(NEVER_SET, AUTO, DEC_10, LONDON, PAID).effective_theme == ThemeKey.christmas


def test_returning_to_classic_lasts_for_that_season_only() -> None:
    opted_out = {(ThemeKey.christmas, SEASON_2026): SeasonalState(opted_out_at=DEC_10)}
    assert evaluate(NEVER_SET, AUTO, DEC_10, LONDON, PAID, opted_out).effective_theme == (
        ThemeKey.classic
    )
    # Last year's opt-out says nothing about this season.
    last_year = {(ThemeKey.christmas, SEASON_2025): SeasonalState(opted_out_at=DEC_10)}
    assert evaluate(NEVER_SET, AUTO, DEC_10, LONDON, PAID, last_year).effective_theme == (
        ThemeKey.christmas
    )
    # Choosing it again explicitly after opting out works as before.
    assert evaluate(chosen(), AUTO, DEC_10, LONDON, PAID, opted_out).effective_theme == (
        ThemeKey.christmas
    )


def test_every_existing_gate_still_applies_to_automatic_activation() -> None:
    free = EntitlementContext(home_id=PAID.home_id, entitled=False)
    assert evaluate(NEVER_SET, AUTO, DEC_10, LONDON, free).effective_theme == ThemeKey.classic
    assert evaluate(NEVER_SET, AUTO, DEC_10, LONDON, NOT_ENTITLED).effective_theme == (
        ThemeKey.classic
    )
    disabled = state(ActivationMode.automatic, SEASON_2026, enabled=False)
    assert evaluate(NEVER_SET, disabled, DEC_10, LONDON, PAID).effective_theme == ThemeKey.classic
    # Outside the window: 1 January is Classic again.
    new_year = at(LONDON, 2027, 1, 1, 0, 1)
    assert evaluate(NEVER_SET, AUTO, new_year, LONDON, PAID).effective_theme == ThemeKey.classic
    # A later season without a new authorisation is Manual.
    next_dec = at(LONDON, 2027, 12, 10, 9)
    assert evaluate(NEVER_SET, AUTO, next_dec, LONDON, PAID).effective_theme == ThemeKey.classic


def test_each_person_is_evaluated_in_their_own_timezone() -> None:
    # 1 December has begun in Auckland while London is still in November.
    instant = at(AUCKLAND, 2026, 12, 1, 6)
    assert instant.astimezone(LONDON).date() == date(2026, 11, 30)
    assert evaluate(NEVER_SET, AUTO, instant, AUCKLAND, PAID).effective_theme == (
        ThemeKey.christmas
    )
    assert evaluate(NEVER_SET, AUTO, instant, LONDON, PAID).effective_theme == ThemeKey.classic


# --- The welcome --------------------------------------------------------------------


def test_invitation_offers_the_welcome_until_it_is_acknowledged() -> None:
    offer = evaluate(NEVER_SET, INVITE, DEC_10, LONDON, PAID)
    assert offer.effective_theme == ThemeKey.classic
    assert offer.welcome is not None
    assert (offer.welcome.theme, offer.welcome.season_starts_on, offer.welcome.mode) == (
        ThemeKey.christmas,
        SEASON_2026,
        ActivationMode.invite,
    )
    seen = {(ThemeKey.christmas, SEASON_2026): SeasonalState(welcomed_at=DEC_10)}
    assert evaluate(NEVER_SET, INVITE, DEC_10, LONDON, PAID, seen).welcome is None
    # Someone who already chose it is not invited to.
    assert evaluate(chosen(), INVITE, DEC_10, LONDON, PAID).welcome is None
    # Last year's acknowledgement does not cover this season.
    last_year = {(ThemeKey.christmas, SEASON_2025): SeasonalState(welcomed_at=DEC_10)}
    assert evaluate(NEVER_SET, INVITE, DEC_10, LONDON, PAID, last_year).welcome is not None


def test_automatic_shows_the_welcome_only_when_switched_on_in_pcc() -> None:
    assert evaluate(NEVER_SET, AUTO, DEC_10, LONDON, PAID).welcome is None
    with_welcome = state(ActivationMode.automatic, SEASON_2026, welcome=True)
    offer = evaluate(NEVER_SET, with_welcome, DEC_10, LONDON, PAID)
    assert offer.welcome is not None and offer.welcome.mode == ActivationMode.automatic
    # Not to someone who opted out, or who is not eligible.
    opted_out = {(ThemeKey.christmas, SEASON_2026): SeasonalState(opted_out_at=DEC_10)}
    assert evaluate(NEVER_SET, with_welcome, DEC_10, LONDON, PAID, opted_out).welcome is None
    free = EntitlementContext(home_id=PAID.home_id, entitled=False)
    assert evaluate(NEVER_SET, with_welcome, DEC_10, LONDON, free).welcome is None
    # Never outside the availability window.
    new_year = at(LONDON, 2027, 1, 1, 9)
    assert evaluate(NEVER_SET, with_welcome, new_year, LONDON, PAID).welcome is None


def test_automatic_welcomes_people_who_already_chose_the_theme() -> None:
    """Owner clarification (2026-12-08): under Automatic with the welcome on,
    the welcome goes to everyone the theme is showing for, whatever the
    activation source. Their own selection stays exactly as it was."""
    with_welcome = state(ActivationMode.automatic, SEASON_2026, welcome=True)
    result = evaluate(chosen(), with_welcome, DEC_10, LONDON, PAID)
    assert result.effective_theme == ThemeKey.christmas
    assert result.activation == ActivationSource.selection
    assert result.selected_theme == ThemeKey.christmas
    assert result.welcome is not None
    assert (result.welcome.theme, result.welcome.season_starts_on, result.welcome.mode) == (
        ThemeKey.christmas,
        SEASON_2026,
        ActivationMode.automatic,
    )
    # Still not when the welcome is off in PCC, once acknowledged, or after
    # opting out this season (even if they chose it again afterwards).
    assert evaluate(chosen(), AUTO, DEC_10, LONDON, PAID).welcome is None
    seen = {(ThemeKey.christmas, SEASON_2026): SeasonalState(welcomed_at=DEC_10)}
    assert evaluate(chosen(), with_welcome, DEC_10, LONDON, PAID, seen).welcome is None
    opted_out = {(ThemeKey.christmas, SEASON_2026): SeasonalState(opted_out_at=DEC_10)}
    again = evaluate(chosen(), with_welcome, DEC_10, LONDON, PAID, opted_out)
    assert (again.effective_theme, again.welcome) == (ThemeKey.christmas, None)
    # Nor in an ineligible Home (the choice is kept), outside the window, or
    # in a season PCC did not authorise.
    free = EntitlementContext(home_id=PAID.home_id, entitled=False)
    assert evaluate(chosen(), with_welcome, DEC_10, LONDON, free).welcome is None
    assert evaluate(chosen(), with_welcome, at(LONDON, 2027, 1, 1, 9), LONDON, PAID).welcome is None
    last_season = state(ActivationMode.automatic, SEASON_2025, welcome=True)
    assert evaluate(chosen(), last_season, DEC_10, LONDON, PAID).welcome is None
    # A selection voided by a PCC disable no longer shows the theme by
    # itself; automatic activation (and its welcome) applies instead.
    reset = {
        ThemeKey.christmas: replace(
            with_welcome[ThemeKey.christmas], selections_reset_at=DEC_10 - timedelta(minutes=1)
        )
    }
    voided = evaluate(chosen(), reset, DEC_10, LONDON, PAID)
    assert (voided.activation, voided.welcome is not None) == (ActivationSource.automatic, True)


def test_manual_and_invite_welcome_rules_are_unchanged_for_a_selection() -> None:
    manual = state(ActivationMode.manual, None, welcome=True)
    assert evaluate(chosen(), manual, DEC_10, LONDON, PAID).welcome is None
    assert evaluate(NEVER_SET, manual, DEC_10, LONDON, PAID).welcome is None
    invite = state(ActivationMode.invite, SEASON_2026, welcome=True)
    assert evaluate(chosen(), invite, DEC_10, LONDON, PAID).welcome is None
    assert evaluate(NEVER_SET, invite, DEC_10, LONDON, PAID).welcome is not None


def test_seasonal_state_is_keyed_so_one_record_never_affects_another() -> None:
    """(theme, season) keys: a decision for one season (or, with more than
    one seasonal theme, for another theme) is never read for this one."""
    other_season = {
        (ThemeKey.christmas, SEASON_2025): SeasonalState(opted_out_at=DEC_10, welcomed_at=DEC_10)
    }
    with_welcome = state(ActivationMode.automatic, SEASON_2026, welcome=True)
    result = evaluate(NEVER_SET, with_welcome, DEC_10, LONDON, PAID, other_season)
    assert result.effective_theme == ThemeKey.christmas
    assert result.welcome is not None


# --- Endpoints ------------------------------------------------------------------------


async def _set_activation(
    mode: ActivationMode = ActivationMode.manual,
    season: date | None = None,
    welcome: bool = False,
) -> None:
    async with SessionFactory() as db:
        await db.execute(
            update(PlatformTheme)
            .where(PlatformTheme.theme_key == "christmas")
            .values(
                activation_mode=mode.value,
                activation_season_starts_on=season,
                welcome_enabled=welcome,
            )
        )
        await db.commit()


@pytest.fixture
async def season_on(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Feature and Christmas on, clock pinned to 10 December 2026 09:00
    London, Manual. Restores Manual and the seeded state afterwards."""
    monkeypatch.setattr(themes, "utc_now", lambda: DEC_10)
    await _restore_christmas()
    await _set_platform(feature=True, christmas=True)
    await _set_activation()
    yield
    await _set_activation()
    await _restore_christmas()
    await _set_platform(feature=False, christmas=False)


async def _states(user_id: uuid.UUID) -> list[UserSeasonalThemeState]:
    async with SessionFactory() as db:
        return list(
            (
                await db.scalars(
                    select(UserSeasonalThemeState).where(UserSeasonalThemeState.user_id == user_id)
                )
            ).all()
        )


async def _preference(user_id: uuid.UUID) -> UserThemePreference | None:
    async with SessionFactory() as db:
        return await db.scalar(
            select(UserThemePreference).where(UserThemePreference.user_id == user_id)
        )


@pytest.mark.asyncio
async def test_existing_configuration_stays_manual(client: AsyncClient, season_on: None) -> None:
    async with SessionFactory() as db:
        row = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == "christmas"))
        assert row is not None
        assert row.activation_mode == "manual"
        assert row.activation_season_starts_on is None
        assert row.welcome_enabled is False
    user_id, home = await _owner(client, "act-manual")
    body = await _get(client, home)
    assert body["effective_theme"] == "classic"
    assert body["activation"] is None
    assert body["welcome"] is None


@pytest.mark.asyncio
async def test_automatic_activation_opt_out_and_manual_return(
    client: AsyncClient, season_on: None
) -> None:
    await _set_activation(ActivationMode.automatic, SEASON_2026)
    user_id, home = await _owner(client, "act-auto")
    body = await _get(client, home)
    assert (body["effective_theme"], body["activation"], body["selected_theme"]) == (
        "christmas",
        "automatic",
        None,
    )
    # Reading never creates or overwrites anything.
    assert await _preference(user_id) is None
    assert await _states(user_id) == []

    # Return to Classic: an opt-out for this season; the switch untouched.
    classic = await _put(client, home, {"selected_theme": "classic"})
    assert classic.status_code == 200, classic.text
    assert classic.json()["effective_theme"] == "classic"
    assert (await _get(client, home))["effective_theme"] == "classic"
    preference = await _preference(user_id)
    assert preference is not None
    assert preference.seasonal_themes_enabled is False
    assert preference.seasonal_themes_changed_at is None
    [opt_out] = await _states(user_id)
    assert (opt_out.theme_key, opt_out.season_starts_on) == ("christmas", SEASON_2026)
    assert opt_out.opted_out_at is not None and opt_out.welcomed_at is None

    # Choosing it again through App Themes works as it always has.
    again = await _put(client, home, CHRISTMAS)
    assert again.status_code == 200, again.text
    assert (again.json()["effective_theme"], again.json()["activation"]) == (
        "christmas",
        "selection",
    )
    # Returning to Classic again keeps it off (no automatic re-activation).
    assert (await _put(client, home, {"selected_theme": "classic"})).json()[
        "effective_theme"
    ] == "classic"
    assert (await _get(client, home))["effective_theme"] == "classic"


@pytest.mark.asyncio
async def test_an_explicit_switch_off_is_never_overridden(
    client: AsyncClient, season_on: None
) -> None:
    user_id, home = await _owner(client, "act-off")
    assert (await _put(client, home, {"seasonal_themes_enabled": False})).status_code == 200
    preference = await _preference(user_id)
    assert preference is not None and preference.seasonal_themes_changed_at is not None
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    body = await _get(client, home)
    assert body["effective_theme"] == "classic"
    assert body["welcome"] is None
    assert body["seasonal_themes_enabled"] is False


@pytest.mark.asyncio
async def test_existing_choices_are_preserved_under_automatic_activation(
    client: AsyncClient, season_on: None
) -> None:
    user_id, home = await _owner(client, "act-keep")
    assert (await _put(client, home, CHRISTMAS)).status_code == 200
    before = await _preference(user_id)
    await _set_activation(ActivationMode.automatic, SEASON_2026)
    body = await _get(client, home)
    assert (body["effective_theme"], body["activation"]) == ("christmas", "selection")
    after = await _preference(user_id)
    assert before is not None and after is not None
    assert (after.selected_theme, after.selected_at, after.seasonal_themes_enabled) == (
        before.selected_theme,
        before.selected_at,
        before.seasonal_themes_enabled,
    )


@pytest.mark.asyncio
async def test_plan_child_and_multiple_home_rules_apply_to_automatic(
    client: AsyncClient, season_on: None
) -> None:
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    # Free: never.
    _, free_home = await _owner(client, "act-free", plan=None)
    free = await _get(client, free_home)
    assert (free["effective_theme"], free["welcome"]) == ("classic", None)
    # The same person: entitled in a Family Home only.
    family_home = uuid.UUID(
        (await unsafe(client, "POST", "/api/v1/groups", json={"name": "Family"})).json()["id"]
    )
    await _set_plan(family_home, SubscriptionPlan.family)
    assert (await _get(client, family_home))["effective_theme"] == "christmas"
    assert (await _get(client, free_home))["effective_theme"] == "classic"
    assert (await _get(client, family_home))["effective_theme"] == "christmas"
    # Losing the entitlement turns it off; regaining it restores it.
    await _set_plan(family_home, SubscriptionPlan.free)
    assert (await _get(client, family_home))["effective_theme"] == "classic"
    await _set_plan(family_home, SubscriptionPlan.ultimate)
    assert (await _get(client, family_home))["effective_theme"] == "christmas"

    # Managed child: only with Family sponsorship.
    group_id, membership_id, child = await _child_session(client)
    home = uuid.UUID(group_id)
    try:
        assert (await _get(child, home))["effective_theme"] == "classic"
        members = await client.get(f"/api/v1/groups/{group_id}/members")
        child_user = next(
            row["user_id"] for row in members.json() if row["membership_id"] == membership_id
        )
        granted = await unsafe(
            client,
            "POST",
            f"/api/v1/groups/{group_id}/members/{child_user}/family-sponsorship",
            json={"confirmed": True, "reason": "Activation test"},
        )
        assert granted.status_code in {200, 201}, granted.text
        sponsored = await _get(child, home)
        assert (sponsored["effective_theme"], sponsored["activation"]) == (
            "christmas",
            "automatic",
        )
    finally:
        await child.aclose()


@pytest.mark.asyncio
async def test_pcc_disable_and_reenable_keep_decisions_and_void_choices(
    client: AsyncClient, season_on: None
) -> None:
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    chooser_id, home = await _owner(client, "act-pcc")
    assert (await _put(client, home, CHRISTMAS)).status_code == 200
    # The emergency disable resets explicit choices (existing contract).
    reset_at = DEC_10 + timedelta(minutes=1)
    await _set_platform(feature=True, christmas=False, reset_at=reset_at)
    assert (await _get(client, home))["effective_theme"] == "classic"
    # Re-enabled within the same authorised season: automatic resumes, but
    # the voided explicit choice is not restored.
    await _set_platform(feature=True, christmas=True, reset_at=reset_at)
    body = await _get(client, home)
    assert (body["effective_theme"], body["activation"], body["selected_theme"]) == (
        "christmas",
        "automatic",
        None,
    )
    # Opt-outs and acknowledgements survive a disable/re-enable.
    assert (
        await _put(client, home, {"selected_theme": "classic", "welcome_acknowledged": "christmas"})
    ).status_code == 200
    await _set_platform(feature=True, christmas=False, reset_at=reset_at)
    await _set_platform(feature=True, christmas=True, reset_at=reset_at)
    body = await _get(client, home)
    assert (body["effective_theme"], body["welcome"]) == ("classic", None)
    [decision] = await _states(chooser_id)
    assert decision.opted_out_at is not None and decision.welcomed_at is not None
    # The global switch off is still a 404 for everyone.
    await _set_platform(feature=False, christmas=True, reset_at=reset_at)
    assert (await client.get("/api/v1/users/me/appearance")).status_code == 404


@pytest.mark.asyncio
async def test_the_welcome_lifecycle(
    client: AsyncClient, season_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    user_id, home = await _owner(client, "act-welcome")
    welcome = (await _get(client, home))["welcome"]
    assert welcome == {
        "theme": "christmas",
        "season_starts_on": "2026-12-01",
        "mode": "automatic",
        "revision": 0,
        "title": "It's Christmas! \U0001f384",
        "message": "Enjoy the Christmas Theme! \U0001f60a",
    }
    # Two devices acknowledge at the same moment: one row, no error.
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url=client.base_url,
        headers={"Origin": str(client.headers["Origin"])},
    ) as second:
        async with SessionFactory() as db:
            email = (await db.get(User, user_id)).email  # type: ignore[union-attr]
        login = await unsafe(
            second, "POST", "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        )
        assert login.status_code == 200, login.text
        assert (await _get(second, home))["welcome"] is not None
        first, other = await asyncio.gather(
            _put(client, home, {"welcome_acknowledged": "christmas"}),
            _put(second, home, {"welcome_acknowledged": "christmas"}),
        )
        assert first.status_code == other.status_code == 200
        # Neither device sees it again.
        assert (await _get(second, home))["welcome"] is None
    assert (await _get(client, home))["welcome"] is None
    [row] = await _states(user_id)
    assert row.welcomed_at is not None and row.opted_out_at is None
    acknowledged_at = row.welcomed_at
    # Idempotent: acknowledging again keeps the first instant.
    assert (await _put(client, home, {"welcome_acknowledged": "christmas"})).status_code == 200
    assert (await _states(user_id))[0].welcomed_at == acknowledged_at
    # Editing the wording does not show it again: acknowledgement is keyed
    # to (person, theme, season), never to the text.
    monkeypatch.setitem(
        TEMPLATES,
        "theme.christmas.welcome",
        replace(TEMPLATES["theme.christmas.welcome"], subject="Merry Christmas!"),
    )
    assert (await _get(client, home))["welcome"] is None
    # Acknowledging is not a preference change and is never a notification.
    preference = await _preference(user_id)
    assert preference is not None and preference.seasonal_themes_changed_at is None


@pytest.mark.asyncio
async def test_the_automatic_welcome_for_an_existing_selection(
    client: AsyncClient, season_on: None
) -> None:
    """People who chose Christmas themselves get the Automatic welcome too
    (Owner clarification, 2026-12-08). Enjoy or dismiss keeps their choice;
    Return to Classic returns them to Classic for this season only, and they
    can still choose Christmas again."""
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    # Enjoy (or closing the sheet): acknowledged, the choice is untouched.
    keep_id, keep_home = await _owner(client, "act-sel-keep")
    assert (await _put(client, keep_home, CHRISTMAS)).status_code == 200
    before = await _preference(keep_id)
    assert before is not None
    offered = await _get(client, keep_home)
    assert (offered["activation"], offered["selected_theme"]) == ("selection", "christmas")
    assert offered["welcome"]["mode"] == "automatic"
    enjoy = await _put(client, keep_home, {"welcome_acknowledged": "christmas"})
    assert enjoy.status_code == 200, enjoy.text
    assert (enjoy.json()["effective_theme"], enjoy.json()["selected_theme"]) == (
        "christmas",
        "christmas",
    )
    assert enjoy.json()["welcome"] is None
    after = await _preference(keep_id)
    assert after is not None
    assert (after.selected_theme, after.selected_at, after.seasonal_themes_changed_at) == (
        before.selected_theme,
        before.selected_at,
        before.seasonal_themes_changed_at,
    )
    [kept] = await _states(keep_id)
    assert kept.welcomed_at is not None and kept.opted_out_at is None

    # Return to Classic: Classic for the rest of the season, the seasonal
    # switch stays on, and Automatic does not apply Christmas again.
    back_id, back_home = await _owner(client, "act-sel-classic")
    assert (await _put(client, back_home, CHRISTMAS)).status_code == 200
    assert (await _get(client, back_home))["welcome"] is not None
    classic = await _put(
        client, back_home, {"selected_theme": "classic", "welcome_acknowledged": "christmas"}
    )
    assert classic.status_code == 200, classic.text
    body = classic.json()
    assert (body["effective_theme"], body["selected_theme"], body["welcome"]) == (
        "classic",
        None,
        None,
    )
    assert body["seasonal_themes_enabled"] is True
    assert (await _get(client, back_home))["effective_theme"] == "classic"
    [decision] = await _states(back_id)
    assert (decision.theme_key, decision.season_starts_on) == ("christmas", SEASON_2026)
    assert decision.opted_out_at is not None and decision.welcomed_at is not None
    # Choosing Christmas again in App Themes still works, with no new welcome.
    again = await _put(client, back_home, CHRISTMAS)
    assert again.status_code == 200, again.text
    assert (again.json()["effective_theme"], again.json()["welcome"]) == ("christmas", None)

    # A selection made during the authorised season, by someone automatic
    # already applied to: the welcome stays until acknowledged.
    new_id, new_home = await _owner(client, "act-sel-during")
    assert (await _get(client, new_home))["activation"] == "automatic"
    chose = await _put(client, new_home, CHRISTMAS)
    assert (chose.json()["activation"], chose.json()["welcome"]["mode"]) == (
        "selection",
        "automatic",
    )
    assert await _states(new_id) == []

    # The welcome off in PCC: nothing is offered to the selection either.
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=False)
    assert (await _get(client, new_home))["welcome"] is None


@pytest.mark.asyncio
async def test_invitation_actions(client: AsyncClient, season_on: None) -> None:
    await _set_activation(ActivationMode.invite, SEASON_2026)
    # "Enable Christmas theme".
    _, home = await _owner(client, "act-invite-yes")
    invite = await _get(client, home)
    assert (invite["effective_theme"], invite["welcome"]["mode"]) == ("classic", "invite")
    enabled = await _put(client, home, {**CHRISTMAS, "welcome_acknowledged": "christmas"})
    assert enabled.status_code == 200, enabled.text
    assert (enabled.json()["effective_theme"], enabled.json()["welcome"]) == ("christmas", None)


@pytest.mark.asyncio
async def test_maybe_later_leaves_the_theme_available(client: AsyncClient, season_on: None) -> None:
    await _set_activation(ActivationMode.invite, SEASON_2026)
    _, home = await _owner(client, "act-invite-later")
    later = await _put(client, home, {"welcome_acknowledged": "christmas"})
    assert (later.json()["effective_theme"], later.json()["welcome"]) == ("classic", None)
    assert (await _get(client, home))["welcome"] is None
    chosen_later = await _put(client, home, CHRISTMAS)
    assert chosen_later.json()["effective_theme"] == "christmas"


@pytest.mark.asyncio
async def test_acknowledgement_validation(
    client: AsyncClient, season_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, home = await _owner(client, "act-ack-bad")
    assert (await _put(client, home, {"welcome_acknowledged": "classic"})).status_code == 422
    assert (await _put(client, home, {"welcome_acknowledged": None})).status_code == 422
    monkeypatch.setattr(themes, "utc_now", lambda: at(LONDON, 2027, 1, 10, 9))
    out_of_season = await _put(client, home, {"welcome_acknowledged": "christmas"})
    assert out_of_season.status_code == 409


@pytest.mark.asyncio
async def test_anonymisation_clears_seasonal_decisions(
    client: AsyncClient, season_on: None
) -> None:
    from mykhaya.routers.platform import _apply_user_anonymise

    await _set_activation(ActivationMode.automatic, SEASON_2026)
    user_id, home = await _owner(client, "act-anon")
    await _put(client, home, {"selected_theme": "classic"})
    assert len(await _states(user_id)) == 1
    async with SessionFactory() as db:
        user = await db.get(User, user_id)
        assert user is not None
        await _apply_user_anonymise(db, user)
        await db.commit()
    assert await _states(user_id) == []


# --- PCC ------------------------------------------------------------------------------


@pytest.fixture
async def admin() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("172.16.0.2", 44100)),
        base_url=ADMIN_ORIGIN,
        headers={"Origin": ADMIN_ORIGIN, "X-Forwarded-For": "127.0.0.1"},
    ) as value:
        yield value


ACTIVATION = "/api/v1/platform/themes/christmas/activation"


@pytest.mark.asyncio
async def test_pcc_authorises_one_season_and_audits_it(
    admin: AsyncClient,
    admin_factory,
    season_on: None,  # noqa: F811
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    response = await admin_unsafe(
        admin,
        "PUT",
        ACTIVATION,
        json={
            "activation_mode": "automatic",
            "welcome_enabled": True,
            "reason": REASON,
            "confirmed": True,
        },
    )
    assert response.status_code == 200, response.text
    activation = response.json()["activation"]
    assert activation["mode"] == "automatic"
    assert activation["season_starts_on"] == "2026-12-01"
    assert activation["effective_mode"] == "automatic"
    assert activation["welcome_enabled"] is True
    assert activation["lapsed"] is False
    assert activation["welcome_template"] == "theme.christmas.welcome"
    assert response.json()["activation_policy"] == "automatic"
    # The theme switch and windows are untouched.
    assert response.json()["enabled"] is True
    [audit] = [row for row in await _audits(operator.id) if "activation" in row.action]
    assert audit.action == "app_theme.activation_updated"
    assert audit.previous_values["activation_mode"] == "manual"
    assert audit.new_values == {
        "theme": "christmas",
        "activation_mode": "automatic",
        "season_starts_on": "2026-12-01",
        "welcome_enabled": True,
    }
    # The same decision again is refused and not audited.
    again = await admin_unsafe(
        admin,
        "PUT",
        ACTIVATION,
        json={
            "activation_mode": "automatic",
            "welcome_enabled": True,
            "reason": REASON,
            "confirmed": True,
        },
    )
    assert again.status_code == 409
    assert len([row for row in await _audits(operator.id) if "activation" in row.action]) == 1


@pytest.mark.asyncio
async def test_pcc_activation_needs_an_operator_a_reason_and_confirmation(
    admin: AsyncClient,
    admin_factory,
    season_on: None,  # noqa: F811
) -> None:
    await _signed_in_operator(admin, admin_factory, PlatformRole.support)
    refused = await admin_unsafe(
        admin,
        "PUT",
        ACTIVATION,
        json={"activation_mode": "automatic", "reason": REASON, "confirmed": True},
    )
    assert refused.status_code == 403
    await _signed_in_operator(admin, admin_factory)
    for body in (
        {"activation_mode": "automatic", "reason": "short", "confirmed": True},
        {"activation_mode": "automatic", "reason": REASON},
        {"activation_mode": "everyone", "reason": REASON, "confirmed": True},
    ):
        assert (await admin_unsafe(admin, "PUT", ACTIVATION, json=body)).status_code == 422


@pytest.mark.asyncio
async def test_pcc_shows_a_lapsed_authorisation_and_authorises_the_next_season(
    admin: AsyncClient,
    admin_factory,
    season_on: None,
    monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    # Authorised last year: lapsed, Manual in force, no job needed.
    await _set_activation(ActivationMode.automatic, SEASON_2025)
    async with SessionFactory() as db:
        row = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == "christmas"))
        status = activation_status(ThemeKey.christmas, row, date(2026, 12, 10))
    assert (status["mode"], status["effective_mode"], status["lapsed"]) == (
        "automatic",
        "manual",
        True,
    )
    # Out of season, a new authorisation is for the next season (pending).
    monkeypatch.setattr(themes, "utc_now", lambda: at(LONDON, 2027, 7, 1, 9))
    await _signed_in_operator(admin, admin_factory)
    response = await admin_unsafe(
        admin,
        "PUT",
        ACTIVATION,
        json={"activation_mode": "invite", "reason": REASON, "confirmed": True},
    )
    assert response.status_code == 200, response.text
    activation = response.json()["activation"]
    assert (activation["season_starts_on"], activation["pending"], activation["lapsed"]) == (
        "2027-12-01",
        True,
        False,
    )
    # Back to Manual clears the season.
    manual = await admin_unsafe(
        admin,
        "PUT",
        ACTIVATION,
        json={"activation_mode": "manual", "reason": REASON, "confirmed": True},
    )
    assert manual.json()["activation"]["season_starts_on"] is None


@pytest.mark.asyncio
async def test_the_welcome_wording_is_editable_but_never_sent(
    admin: AsyncClient,
    admin_factory,  # noqa: F811
) -> None:
    template = TEMPLATES["theme.christmas.welcome"]
    assert template.deliverable is False
    assert all(
        entry.deliverable for key, entry in TEMPLATES.items() if not key.startswith("theme.")
    )
    await _signed_in_operator(admin, admin_factory)
    async with SessionFactory() as db:
        user_id = await db.scalar(select(User.id).limit(1))
    refused = await admin_unsafe(
        admin,
        "POST",
        "/api/v1/platform/notification-templates/theme.christmas.welcome/test-send",
        json={"recipient_user_id": str(user_id), "reason": REASON, "confirmed": True},
    )
    assert refused.status_code == 409, refused.text
    # The SMTP test (an email to any address) refuses it before any email work.
    emailed = await admin_unsafe(
        admin,
        "POST",
        "/api/v1/platform/notification-templates/theme.christmas.welcome/test",
        json={"recipient": "someone@example.com", "reason": REASON, "confirmed": True},
    )
    assert emailed.status_code == 409, emailed.text
    listed = await admin.get("/api/v1/platform/notification-templates")
    assert listed.status_code == 200
    rows = listed.json()
    rows = rows["templates"] if isinstance(rows, dict) else rows
    [welcome] = [row for row in rows if row["template_type"] == "theme.christmas.welcome"]
    assert welcome["deliverable"] is False
    assert welcome["module"] == "app_themes"


def test_nothing_here_can_change_a_native_icon() -> None:
    """Activation, opt-outs and the welcome are server-side theme state only.
    The iOS icon is device state changed solely by the person
    (components/themes/home-screen-icon.tsx); nothing in the API refers to it."""
    import inspect

    from mykhaya import theme_admin
    from mykhaya.routers import platform_themes, users

    for module in (themes, theme_admin, platform_themes, users):
        source = inspect.getsource(module).lower()
        assert "appicon" not in source and "alternate_icon" not in source


# --- The welcome wording is never sent (server boundary) -----------------------------


@pytest.mark.asyncio
async def test_the_welcome_can_never_be_rendered_as_an_email() -> None:
    from mykhaya.config import get_settings
    from mykhaya.notifications.templates import render_notification_email

    async with SessionFactory() as db:
        with pytest.raises(ValueError, match="never sent"):
            await render_notification_email(
                db, get_settings(), "theme.christmas.welcome", {"theme_name": "Christmas"}
            )


def test_only_the_appearance_answer_renders_the_welcome_and_nothing_delivers_it() -> None:
    """Structural guarantee: the welcome template is referenced only by the
    theme registry, the appearance response and PCC's read-only preview
    (routers/platform_themes.py, rendered only), and no module that calls
    notify() (in-app, push, email) refers to it or to welcome templates."""
    import pathlib

    root = pathlib.Path(themes.__file__).parent
    referencing = sorted(
        str(path.relative_to(root)).replace("\\", "/")
        for path in root.rglob("*.py")
        if "theme.christmas.welcome" in path.read_text(encoding="utf-8")
        or "welcome_template" in path.read_text(encoding="utf-8")
    )
    assert referencing == [
        "notifications/default_templates.py",
        "routers/platform_themes.py",
        "routers/users.py",
        "theme_admin.py",
        "themes.py",
    ]
    for name in ("routers/users.py", "routers/platform_themes.py", "theme_admin.py", "themes.py"):
        source = (root / name).read_text(encoding="utf-8")
        assert "await notify(" not in source and "render_notification_email(" not in source


def test_every_existing_template_keeps_its_delivery_behaviour() -> None:
    non_deliverable = sorted(key for key, entry in TEMPLATES.items() if not entry.deliverable)
    assert non_deliverable == ["theme.christmas.welcome"]


def test_home_migration_keeps_an_explicit_switch_from_an_older_package() -> None:
    from mykhaya.tools.home_migration import _with_switch_provenance

    older = {
        "id": "x",
        "user_id": "u",
        "seasonal_themes_enabled": False,
        "updated_at": "2026-11-30T10:00:00+00:00",
    }
    assert _with_switch_provenance(older)["seasonal_themes_changed_at"] == older["updated_at"]
    newer = {**older, "seasonal_themes_changed_at": None}
    assert _with_switch_provenance(newer) is newer
