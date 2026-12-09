"""Seasonal welcome reissue (ADR 0015 amendment, Owner approval 2026-12-08):
a global announcement revision per seasonal theme and occurrence, offered
to everyone eligible when they are next evaluated, with add-only
acknowledgements identified by theme, occurrence and revision.

See docs/architecture/app-themes.md ("Reissuing the seasonal welcome").
"""

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text, update
from test_app_themes import (
    LONDON,
    ORIGIN,
    PAID,
    _child_session,
    _owner,
    _set_plan,
    _set_platform,
    at,
)
from test_app_themes import client as client  # noqa: F401
from test_app_themes_activation import (
    DEC_10,
    EXPLICIT_OFF,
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
from test_support_tickets import PASSWORD, unsafe

from mykhaya import themes
from mykhaya.db import SessionFactory
from mykhaya.main import app
from mykhaya.models import (
    PlatformRole,
    PlatformSession,
    PlatformSetting,
    PlatformTheme,
    SubscriptionPlan,
    User,
    UserSeasonalEnablementGrant,
    UserSeasonalThemeState,
    UserSeasonalWelcomeAcknowledgement,
    UserThemePreference,
)
from mykhaya.theme_admin import ThemeAdminError, reissue_welcome
from mykhaya.themes import (
    SEASONAL_ENABLEMENT_SETTING_KEY,
    ActivationMode,
    SeasonalState,
    ThemeKey,
    current_welcome_revision,
    evaluate,
)
from mykhaya.tools.home_migration import (
    ENVIRONMENT_LOCAL_TABLES,
    TABLE_CLASSIFICATIONS,
    TABLE_ORDER,
    _canonical_payload,
)

ADMIN_ORIGIN = "http://admin.localhost:8080"
PATH = "/api/v1/users/me/appearance"
BASE = "/api/v1/platform/themes"
REISSUE = f"{BASE}/christmas/welcome/reissue"
POLICY = f"{BASE}/seasonal-enablement"
ENABLE_ALL = f"{POLICY}/enable-all"
REASON = "Reissue the Christmas welcome for testing"
SEASON_2027 = date(2027, 12, 1)
DEC_10_2027 = at(LONDON, 2027, 12, 10, 9)


def reissued(revision: int, season: date = SEASON_2026, **values: object):
    """Automatic with the welcome on, reissued to `revision` for `season`."""
    base = state(ActivationMode.automatic, SEASON_2026, welcome=True)[ThemeKey.christmas]
    return {
        ThemeKey.christmas: replace(
            base,
            welcome_revision=revision,
            welcome_revision_season_starts_on=season if revision else None,
            **values,  # type: ignore[arg-type]
        )
    }


def offer(seasonal=None, preference=NEVER_SET, states=None, supported=True):
    value = evaluate(
        preference,
        states if states is not None else reissued(2),
        DEC_10,
        LONDON,
        PAID,
        seasonal or {},
        welcome_revisions=supported,
    )
    return value.welcome


def decided(**values: object) -> dict:
    return {(ThemeKey.christmas, SEASON_2026): SeasonalState(**values)}  # type: ignore[arg-type]


# --- Pure evaluation ------------------------------------------------------------------


def test_a_revision_belongs_to_one_seasonal_occurrence() -> None:
    current = reissued(3)[ThemeKey.christmas]
    assert current_welcome_revision(current, SEASON_2026) == 3
    # Next year (or any other occurrence) starts with the original welcome,
    # even though the stored number is unchanged.
    assert current_welcome_revision(current, SEASON_2027) == 0
    assert current_welcome_revision(None, SEASON_2026) == 0
    assert current_welcome_revision(reissued(0)[ThemeKey.christmas], SEASON_2026) == 0


def test_a_supporting_client_is_offered_only_the_latest_revision() -> None:
    welcomed = DEC_10 - timedelta(days=5)
    # Acknowledged the original and revision 1: only revision 2 is offered.
    latest = offer(decided(welcomed_at=welcomed, acknowledged_revisions=frozenset({1})))
    assert latest is not None and (latest.revision, latest.season_starts_on) == (2, SEASON_2026)
    # Never saw anything: still only the latest, never a queue.
    first = offer()
    assert first is not None and first.revision == 2
    # Acknowledged revision 2: nothing more, whatever happened to earlier ones.
    assert offer(decided(acknowledged_revisions=frozenset({2}))) is None


def test_an_older_client_keeps_the_original_welcome_behaviour() -> None:
    welcomed = DEC_10 - timedelta(days=5)
    # It could not acknowledge a later revision, so it is never offered one.
    assert offer(decided(welcomed_at=welcomed), supported=False) is None
    original = offer(supported=False)
    assert original is not None and original.revision == 0
    # A later revision acknowledged elsewhere never counts as the original.
    still = offer(decided(acknowledged_revisions=frozenset({2})), supported=False)
    assert still is not None and still.revision == 0


def test_after_a_downgrade_a_later_acknowledgement_does_not_cover_the_original() -> None:
    """Documented rollback limitation: a downgrade drops the revision (so it
    reads as 0) and the later-revision acknowledgements. Someone who only
    ever acknowledged revision 1 then has no welcomed_at and is offered the
    original welcome again. welcomed_at is never written to hide this."""
    only_later = decided(acknowledged_revisions=frozenset({1}))
    original = offer(only_later, states=reissued(0))
    assert original is not None and original.revision == 0
    assert offer({}, states=reissued(0)) is not None
    welcomed = decided(welcomed_at=DEC_10 - timedelta(days=1))
    assert offer(welcomed, states=reissued(0)) is None


def test_a_reissue_never_overrides_personal_decisions() -> None:
    # Returned to Classic this season (opt-out): not offered.
    assert offer(decided(opted_out_at=DEC_10 - timedelta(days=1))) is None
    # Switched seasonal themes off themselves: not offered.
    assert offer(preference=EXPLICIT_OFF) is None
    # Invite: someone who already chose the theme is not invited again.
    invite = reissued(1, activation_mode=ActivationMode.invite)
    assert offer(preference=chosen(), states=invite) is None
    invited = offer(states=invite)
    assert invited is not None and (invited.mode, invited.revision) == (ActivationMode.invite, 1)
    # Automatic with the welcome switched off: nothing.
    assert offer(states=reissued(1, welcome_enabled=False)) is None


def test_reissuing_changes_nothing_but_the_welcome() -> None:
    before = evaluate(NEVER_SET, reissued(0), DEC_10, LONDON, PAID, {}, welcome_revisions=True)
    after = evaluate(NEVER_SET, reissued(5), DEC_10, LONDON, PAID, {}, welcome_revisions=True)
    assert (after.effective_theme, after.seasonal_themes_enabled, after.activation) == (
        before.effective_theme,
        before.seasonal_themes_enabled,
        before.activation,
    )
    assert before.welcome is not None and after.welcome is not None
    assert (before.welcome.revision, after.welcome.revision) == (0, 5)


# --- Consumer API ---------------------------------------------------------------------


async def _reset_revision() -> None:
    async with SessionFactory() as db:
        await db.execute(
            update(PlatformTheme)
            .where(PlatformTheme.theme_key == "christmas")
            .values(
                welcome_revision=0,
                welcome_revision_season_starts_on=None,
                welcome_reissued_at=None,
                welcome_reissued_by=None,
            )
        )
        await db.execute(delete(UserSeasonalEnablementGrant))
        await db.execute(
            delete(PlatformSetting).where(PlatformSetting.key == SEASONAL_ENABLEMENT_SETTING_KEY)
        )
        await db.commit()


@pytest.fixture
async def season(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Feature and Christmas on, clock pinned to 10 December 2026 09:00
    London, Automatic with the welcome on, revision 0. Restores all of it."""
    monkeypatch.setattr(themes, "utc_now", lambda: DEC_10)
    await _reset_revision()
    await _restore_christmas()
    await _set_platform(feature=True, christmas=True)
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    yield
    await _reset_revision()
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
    """A signed-in consumer with their own session and Home. `supported`
    clients declare welcome_revisions=true, exactly as the current web app."""

    def __init__(self, client: AsyncClient, user_id: uuid.UUID, home: uuid.UUID) -> None:
        self.client = client
        self.user_id = user_id
        self.home = home

    def _params(self, home: uuid.UUID | None, supported: bool) -> dict[str, str]:
        params = {"home_id": str(home or self.home)}
        if supported:
            params["welcome_revisions"] = "true"
        return params

    async def get(self, *, supported: bool = True, home: uuid.UUID | None = None) -> dict:
        response = await self.client.get(PATH, params=self._params(home, supported))
        assert response.status_code == 200, response.text
        return response.json()

    async def put(self, body: dict, *, supported: bool = True):
        params = self._params(None, supported)
        query = "&".join(f"{key}={value}" for key, value in params.items() if key != "home_id")
        return await unsafe(
            self.client,
            "PUT",
            f"{PATH}?{query}" if query else PATH,
            json={**body, "home_id": str(self.home)},
        )

    async def acknowledge(self, welcome: dict, **overrides: object):
        body = {
            "welcome_acknowledged": welcome["theme"],
            "welcome_season_starts_on": welcome["season_starts_on"],
            "welcome_revision": welcome["revision"],
            **overrides,
        }
        return await self.put(body)


async def _person(prefix: str, plan: SubscriptionPlan | None) -> AsyncIterator[Person]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as value:
        user_id, home = await _owner(value, prefix, plan)
        yield Person(value, user_id, home)


@pytest.fixture
async def people() -> AsyncIterator:
    opened: list = []

    async def make(prefix: str, plan: SubscriptionPlan | None = SubscriptionPlan.family):
        generator = _person(prefix, plan)
        opened.append(generator)
        return await anext(generator)

    yield make
    for generator in opened:
        await generator.aclose()


async def _reissue(
    admin: AsyncClient, revision: int, season: str = "2026-12-01", **overrides: object
):
    return await admin_unsafe(
        admin,
        "POST",
        REISSUE,
        json={
            "expected_season_starts_on": season,
            "expected_revision": revision,
            "reason": REASON,
            "confirmed": True,
            **overrides,
        },
    )


async def _acknowledgements(user_id: uuid.UUID) -> list[tuple[str, date, int]]:
    async with SessionFactory() as db:
        rows = await db.scalars(
            select(UserSeasonalWelcomeAcknowledgement)
            .where(UserSeasonalWelcomeAcknowledgement.user_id == user_id)
            .order_by(UserSeasonalWelcomeAcknowledgement.revision)
        )
        return [(row.theme_key, row.season_starts_on, row.revision) for row in rows]


async def _theme_row() -> PlatformTheme:
    async with SessionFactory() as db:
        row = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == "christmas"))
        assert row is not None
        return row


async def _snapshot() -> dict[str, list[tuple]]:
    """Every personal and policy row, every column: proof nothing changed."""
    tables = tuple(
        model.__table__
        for model in (
            UserThemePreference,
            UserSeasonalThemeState,
            UserSeasonalEnablementGrant,
            UserSeasonalWelcomeAcknowledgement,
        )
    )
    async with SessionFactory() as db:
        found = {
            table.name: [
                tuple(row) for row in (await db.execute(select(table).order_by(table.c.id))).all()
            ]
            for table in tables
        }
        found["policy"] = [
            tuple(row)
            for row in (
                await db.execute(
                    text("SELECT key, value FROM platform_settings WHERE key = :key"),
                    {"key": SEASONAL_ENABLEMENT_SETTING_KEY},
                )
            ).all()
        ]
    return found


@pytest.mark.asyncio
async def test_original_then_reissued_welcome_end_to_end(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    operator = await _signed_in_operator(admin, admin_factory, PlatformRole.administrator)
    person = await people("wr-e2e")
    # 1-3: the original welcome, acknowledged once, then never again.
    original = (await person.get())["welcome"]
    assert (original["revision"], original["season_starts_on"]) == (0, "2026-12-01")
    acknowledged = await person.acknowledge(original)
    assert acknowledged.status_code == 200, acknowledged.text
    assert acknowledged.json()["welcome"] is None
    assert (await person.get())["welcome"] is None
    [row] = await _states(person.user_id)
    welcomed_at = row.welcomed_at
    assert welcomed_at is not None
    # 4: PCC reissues.
    reissue = await _reissue(admin, 0)
    assert reissue.status_code == 200, reissue.text
    welcome = reissue.json()["activation"]["welcome"]
    assert (welcome["revision"], welcome["acknowledgements"]) == (1, 0)
    assert welcome["reissued_by"] == operator.display_name
    assert welcome["reissued_at"] is not None
    # 5-7: the existing session's next evaluation offers revision 1 only.
    offered = (await person.get())["welcome"]
    assert (offered["revision"], offered["season_starts_on"]) == (1, "2026-12-01")
    assert (await person.acknowledge(offered)).status_code == 200
    assert (await person.get())["welcome"] is None
    # 8: both acknowledgements intact; the original's instant unchanged.
    [row] = await _states(person.user_id)
    assert row.welcomed_at == welcomed_at
    assert await _acknowledgements(person.user_id) == [("christmas", SEASON_2026, 1)]
    listing = (await admin.get(BASE)).json()
    christmas = next(item for item in listing["themes"] if item["key"] == "christmas")
    assert christmas["activation"]["welcome"]["acknowledgements"] == 1
    # Repeated reissues: only the latest is offered, and a stale
    # acknowledgement of revision 1 never acknowledges revision 2.
    assert (await _reissue(admin, 1)).status_code == 200
    latest = (await person.get())["welcome"]
    assert latest["revision"] == 2
    stale = await person.acknowledge(offered)
    assert stale.status_code == 200, stale.text
    assert stale.json()["welcome"]["revision"] == 2
    assert await _acknowledgements(person.user_id) == [("christmas", SEASON_2026, 1)]
    [audit_one, audit_two] = [
        row for row in await _audits(operator.id) if row.action == "app_theme.welcome_reissued"
    ]
    assert audit_one.reason == REASON
    assert audit_one.administrator_id == operator.id
    assert audit_one.previous_values == {
        "theme": "christmas",
        "season_starts_on": "2026-12-01",
        "welcome_revision": 0,
    }
    assert audit_one.new_values["welcome_revision"] == 1
    assert audit_one.new_values["season_starts_on"] == "2026-12-01"
    assert audit_two.previous_values["welcome_revision"] == 1
    assert audit_two.new_values["welcome_revision"] == 2


@pytest.mark.asyncio
async def test_an_older_client_never_sees_a_revision_it_cannot_acknowledge(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    welcomed = await people("wr-legacy-welcomed")
    fresh = await people("wr-legacy-fresh")
    legacy_ack = await welcomed.put({"welcome_acknowledged": "christmas"}, supported=False)
    assert legacy_ack.status_code == 200, legacy_ack.text
    assert (await _reissue(admin, 0)).status_code == 200
    # Older client: exactly the original behaviour (acknowledged: nothing).
    assert (await welcomed.get(supported=False))["welcome"] is None
    # A legacy acknowledgement never acknowledges the new revision.
    assert (await welcomed.get())["welcome"]["revision"] == 1
    # Never acknowledged anything: the older client gets the original once.
    legacy = (await fresh.get(supported=False))["welcome"]
    assert legacy is not None and legacy["revision"] == 0
    response = await fresh.put({"welcome_acknowledged": "christmas"}, supported=False)
    assert response.status_code == 200
    assert response.json()["welcome"] is None
    assert (await fresh.get(supported=False))["welcome"] is None
    assert await _acknowledgements(fresh.user_id) == []
    # A current client still gets the current revision.
    assert (await fresh.get())["welcome"]["revision"] == 1


@pytest.mark.asyncio
async def test_acknowledgements_must_identify_the_presented_announcement(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    person = await people("wr-validate")
    assert (await _reissue(admin, 0)).status_code == 200
    welcome = (await person.get())["welcome"]
    # A revision not yet issued, another season (December 2025 or 2027,
    # even with the same revision number), malformed requests.
    for overrides, expected in (
        ({"welcome_revision": 2}, 409),
        ({"welcome_season_starts_on": "2025-12-01"}, 409),
        ({"welcome_season_starts_on": "2027-12-01"}, 409),
        ({"welcome_revision": -1}, 422),
        ({"welcome_season_starts_on": "not-a-date"}, 422),
        ({"welcome_acknowledged": "classic"}, 422),
    ):
        response = await person.acknowledge(welcome, **overrides)
        assert response.status_code == expected, (overrides, response.text)
    for body in (
        {"welcome_revision": 1, "welcome_season_starts_on": "2026-12-01"},
        {"welcome_acknowledged": "christmas", "welcome_revision": 1},
        {"welcome_season_starts_on": "2026-12-01"},
    ):
        assert (await person.put(body)).status_code == 422, body
    # Refused requests recorded nothing: the welcome is still offered, and a
    # retry with the presented identity succeeds (a failed acknowledgement
    # never suppresses an unacknowledged revision).
    assert await _acknowledgements(person.user_id) == []
    assert (await person.get())["welcome"]["revision"] == 1
    retry = await person.acknowledge(welcome)
    assert retry.status_code == 200
    assert await _acknowledgements(person.user_id) == [("christmas", SEASON_2026, 1)]
    # Idempotent: a repeat changes nothing.
    async with SessionFactory() as db:
        first = await db.scalar(
            select(UserSeasonalWelcomeAcknowledgement.acknowledged_at).where(
                UserSeasonalWelcomeAcknowledgement.user_id == person.user_id
            )
        )
    assert (await person.acknowledge(welcome)).status_code == 200
    async with SessionFactory() as db:
        again = await db.scalar(
            select(UserSeasonalWelcomeAcknowledgement.acknowledged_at).where(
                UserSeasonalWelcomeAcknowledgement.user_id == person.user_id
            )
        )
    assert again == first


@pytest.mark.asyncio
async def test_concurrent_acknowledgements_and_reissues(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    person = await people("wr-concurrent")
    assert (await _reissue(admin, 0)).status_code == 200
    welcome = (await person.get())["welcome"]
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as second:
        async with SessionFactory() as db:
            email = (await db.get(User, person.user_id)).email  # type: ignore[union-attr]
        login = await unsafe(
            second, "POST", "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        )
        assert login.status_code == 200, login.text
        other = Person(second, person.user_id, person.home)
        first, again = await asyncio.gather(person.acknowledge(welcome), other.acknowledge(welcome))
        assert first.status_code == again.status_code == 200
    assert await _acknowledgements(person.user_id) == [("christmas", SEASON_2026, 1)]
    # Two confirmations of the same review: exactly one new revision.
    responses = await asyncio.gather(_reissue(admin, 1), _reissue(admin, 1))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert (await _theme_row()).welcome_revision == 2
    # An acknowledgement racing a reissue records the revision presented.
    racing = (await person.get())["welcome"]
    acknowledged, reissue = await asyncio.gather(person.acknowledge(racing), _reissue(admin, 2))
    assert acknowledged.status_code == 200 and reissue.status_code == 200
    assert (await _acknowledgements(person.user_id))[-1] == ("christmas", SEASON_2026, 2)
    assert (await person.get())["welcome"]["revision"] == 3


@pytest.mark.asyncio
async def test_reissue_is_refused_unless_the_welcome_can_be_offered(
    season: None, admin: AsyncClient, admin_factory
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    # A stale review: another revision or another season changes nothing.
    assert (await _reissue(admin, 1)).status_code == 409
    assert (await _reissue(admin, 0, season="2025-12-01")).status_code == 409
    assert (await _reissue(admin, 0, season="2027-12-01")).status_code == 409
    # Manual: no reissue. Automatic with the welcome off: none either.
    await _set_activation()
    manual = await _reissue(admin, 0)
    assert manual.status_code == 409 and "Invite or Automatic" in manual.text
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=False)
    assert (await _reissue(admin, 0)).status_code == 409
    # Disabled theme: none.
    await _set_activation(ActivationMode.automatic, SEASON_2026, welcome=True)
    await _set_platform(feature=True, christmas=False)
    assert (await _reissue(admin, 0)).status_code == 409
    await _set_platform(feature=True, christmas=True)
    # Classic has no welcome; an unknown theme does not exist.
    classic = await admin_unsafe(
        admin,
        "POST",
        f"{BASE}/classic/welcome/reissue",
        json={
            "expected_season_starts_on": "2026-12-01",
            "expected_revision": 0,
            "reason": REASON,
            "confirmed": True,
        },
    )
    assert classic.status_code == 409
    row = await _theme_row()
    assert (row.welcome_revision, row.welcome_revision_season_starts_on) == (0, None)
    assert [row for row in await _audits(operator.id) if "welcome" in row.action] == []
    # Invite: allowed.
    await _set_activation(ActivationMode.invite, SEASON_2026)
    assert (await _reissue(admin, 0)).status_code == 200


@pytest.mark.asyncio
async def test_activation_wording_and_welcome_changes_never_increment_the_revision(
    season: None, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    assert (await _reissue(admin, 0)).status_code == 200
    for mode, welcome in (("automatic", False), ("invite", False), ("manual", False)):
        response = await admin_unsafe(
            admin,
            "PUT",
            f"{BASE}/christmas/activation",
            json={
                "activation_mode": mode,
                "welcome_enabled": welcome,
                "reason": REASON,
                "confirmed": True,
            },
        )
        assert response.status_code == 200, response.text
    disabled = await admin_unsafe(
        admin,
        "PUT",
        f"{BASE}/christmas",
        json={"enabled": False, "reason": REASON, "confirmed": True},
    )
    assert disabled.status_code == 200, disabled.text
    row = await _theme_row()
    assert (row.welcome_revision, row.welcome_revision_season_starts_on) == (1, SEASON_2026)


@pytest.mark.asyncio
async def test_pcc_reports_the_announcement_and_its_resolved_wording(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory, PlatformRole.readonly)
    listing = await admin.get(BASE)
    assert listing.status_code == 200
    christmas = next(item for item in listing.json()["themes"] if item["key"] == "christmas")
    welcome = christmas["activation"]["welcome"]
    # Aggregate across everyone (the test database is shared): compared
    # before and after one acknowledgement below.
    counted = welcome.pop("acknowledgements")
    assert welcome == {
        "season_starts_on": "2026-12-01",
        "revision": 0,
        "reissued_at": None,
        "reissued_by": None,
        "reissue_refusal": None,
        "preview": {
            "title": "It's Christmas! \U0001f384",
            "message": "Enjoy the Christmas Theme! \U0001f60a",
        },
    }
    person = await people("wr-count")
    assert (await person.acknowledge((await person.get())["welcome"])).status_code == 200
    listing = await admin.get(BASE)
    christmas = next(item for item in listing.json()["themes"] if item["key"] == "christmas")
    assert christmas["activation"]["welcome"]["acknowledgements"] == counted + 1
    await _set_activation()
    listing = await admin.get(BASE)
    christmas = next(item for item in listing.json()["themes"] if item["key"] == "christmas")
    assert "Invite or Automatic" in christmas["activation"]["welcome"]["reissue_refusal"]


# --- Eligibility at offer time ----------------------------------------------------------


@pytest.mark.asyncio
async def test_reissue_preserves_every_personal_choice_and_policy(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    opted_out = await people("wr-optout")
    switched_off = await people("wr-off")
    granted = await people("wr-granted")
    # Opted out this season by returning to Classic during Automatic.
    assert (await opted_out.put({"selected_theme": "classic"})).status_code == 200
    # Switched off before PCC's enablement action, which granted them, then
    # acknowledged the original welcome (the DEV account's exact situation).
    assert (await granted.put({"seasonal_themes_enabled": False})).status_code == 200
    policy = await admin_unsafe(
        admin,
        "PUT",
        POLICY,
        json={"mode": "enabled_by_default", "reason": REASON, "confirmed": True},
    )
    assert policy.status_code == 200, policy.text
    impact = (await admin.get(f"{POLICY}/impact")).json()
    enable = await admin_unsafe(
        admin,
        "POST",
        ENABLE_ALL,
        json={"expected_eligible": impact["eligible"], "reason": REASON, "confirmed": True},
    )
    assert enable.status_code == 200, enable.text
    # Switched off themselves after the action, so it does not cover them.
    assert (await switched_off.put({"seasonal_themes_enabled": False})).status_code == 200
    original = (await granted.get())["welcome"]
    assert (await granted.acknowledge(original)).status_code == 200
    stored = await _preference(granted.user_id)
    assert stored is not None and stored.seasonal_themes_enabled is False
    before = await _snapshot()
    assert (await _reissue(admin, 0)).status_code == 200
    assert await _snapshot() == before
    assert (await opted_out.get())["welcome"] is None
    assert (await switched_off.get())["welcome"] is None
    body = await granted.get()
    assert body["seasonal_themes_source"] == "administrative_enablement"
    assert body["welcome"]["revision"] == 1
    assert (await granted.acknowledge(body["welcome"])).status_code == 200
    assert (await granted.get())["welcome"] is None
    # Acknowledging stored nothing but the acknowledgement.
    after = await _preference(granted.user_id)
    assert after is not None
    assert (after.seasonal_themes_enabled, after.seasonal_themes_changed_at) == (
        stored.seasonal_themes_enabled,
        stored.seasonal_themes_changed_at,
    )


@pytest.mark.asyncio
async def test_eligibility_is_decided_when_the_welcome_is_offered(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    person = await people("wr-plan", plan=SubscriptionPlan.free)
    created = await unsafe(person.client, "POST", "/api/v1/groups", json={"name": "Paid Home"})
    assert created.status_code == 201, created.text
    paid_home = uuid.UUID(created.json()["id"])
    await _set_plan(paid_home, SubscriptionPlan.ultimate)
    assert (await _reissue(admin, 0)).status_code == 200
    # Not entitled in the active Home: nothing, in that Home only.
    assert (await person.get())["welcome"] is None
    assert (await person.get(home=paid_home))["welcome"]["revision"] == 1
    # Entitled later (after the reissue): offered then.
    await _set_plan(person.home, SubscriptionPlan.family)
    assert (await person.get())["welcome"]["revision"] == 1
    # Losing the entitlement again: nothing.
    await _set_plan(person.home, SubscriptionPlan.free)
    assert (await person.get())["welcome"] is None


@pytest.mark.asyncio
async def test_children_follow_sponsorship_when_offered(
    season: None, client: AsyncClient, admin: AsyncClient, admin_factory
) -> None:
    await _signed_in_operator(admin, admin_factory)
    assert (await _reissue(admin, 0)).status_code == 200
    group_id, membership_id, child = await _child_session(client)
    home = uuid.UUID(group_id)
    await _set_plan(home, SubscriptionPlan.family)
    params = {"home_id": group_id, "welcome_revisions": "true"}
    try:
        # A Family Home, but the child is not sponsored yet: nothing.
        unsponsored = await child.get(PATH, params=params)
        assert unsponsored.json()["welcome"] is None
        members = await client.get(f"/api/v1/groups/{group_id}/members")
        child_user = next(
            uuid.UUID(row["user_id"])
            for row in members.json()
            if row["membership_id"] == membership_id
        )
        granted = await unsafe(
            client,
            "POST",
            f"/api/v1/groups/{group_id}/members/{child_user}/family-sponsorship",
            json={"confirmed": True, "reason": "Welcome reissue test"},
        )
        assert granted.status_code in {200, 201}, granted.text
        sponsored = await child.get(PATH, params=params)
        assert sponsored.json()["welcome"]["revision"] == 1
    finally:
        await child.aclose()


@pytest.mark.asyncio
async def test_a_new_season_starts_with_the_original_welcome(
    season: None, people, admin: AsyncClient, admin_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _signed_in_operator(admin, admin_factory)
    person = await people("wr-rollover")
    assert (await _reissue(admin, 0)).status_code == 200
    welcome_2026 = (await person.get())["welcome"]
    assert welcome_2026["revision"] == 1
    # December 2027, authorised again: the 2026 revision does not apply.
    monkeypatch.setattr(themes, "utc_now", lambda: DEC_10_2027)
    await _set_activation(ActivationMode.automatic, SEASON_2027, welcome=True)
    welcome_2027 = (await person.get())["welcome"]
    assert (welcome_2027["revision"], welcome_2027["season_starts_on"]) == (0, "2027-12-01")
    # A stale December 2026 acknowledgement (same revision number as well)
    # can never acknowledge December 2027's announcement.
    assert (await person.acknowledge(welcome_2026)).status_code == 409
    assert (await person.acknowledge({**welcome_2026, "revision": 0})).status_code == 409
    assert (await person.get())["welcome"]["season_starts_on"] == "2027-12-01"
    # A PCC review from December 2026 cannot reissue December 2027.
    assert (await _reissue(admin, 1, season="2026-12-01")).status_code == 409
    assert (await _reissue(admin, 0, season="2027-12-01")).status_code == 200
    row = await _theme_row()
    assert (row.welcome_revision, row.welcome_revision_season_starts_on) == (1, SEASON_2027)


# --- Security ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_only_owner_and_administrator_may_reissue_with_every_safeguard(
    season: None, admin: AsyncClient, admin_factory
) -> None:
    for role in (PlatformRole.support, PlatformRole.security, PlatformRole.readonly):
        await _signed_in_operator(admin, admin_factory, role)
        assert (await _reissue(admin, 0)).status_code == 403, role
    operator = await _signed_in_operator(admin, admin_factory, PlatformRole.owner)
    for body in (
        {"expected_season_starts_on": "2026-12-01", "expected_revision": 0, "reason": "short"},
        {"expected_season_starts_on": "2026-12-01", "expected_revision": 0, "reason": REASON},
        {"expected_revision": 0, "reason": REASON, "confirmed": True},
        {"expected_season_starts_on": "2026-12-01", "reason": REASON, "confirmed": True},
        {
            "expected_season_starts_on": "2026-12-01",
            "expected_revision": -1,
            "reason": REASON,
            "confirmed": True,
        },
    ):
        assert (await admin_unsafe(admin, "POST", REISSUE, json=body)).status_code == 422, body
    no_csrf = await admin.post(
        REISSUE,
        json={
            "expected_season_starts_on": "2026-12-01",
            "expected_revision": 0,
            "reason": REASON,
            "confirmed": True,
        },
    )
    assert no_csrf.status_code == 403
    async with SessionFactory() as db:
        await db.execute(
            update(PlatformSession)
            .where(PlatformSession.administrator_id == operator.id)
            .values(authenticated_at=datetime.now(UTC) - timedelta(hours=2))
        )
        await db.commit()
    stale = await _reissue(admin, 0)
    assert stale.status_code == 403 and "Recent administrator authentication" in stale.text
    assert (await _theme_row()).welcome_revision == 0
    assert await _audits(operator.id) == []
    await _signed_in_operator(admin, admin_factory, PlatformRole.administrator)
    assert (await _reissue(admin, 0)).status_code == 200


@pytest.mark.asyncio
async def test_the_reissue_route_is_not_reachable_from_the_consumer_host(season: None) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("127.0.0.1", 44001)),
        base_url="http://localhost:8080",
        cookies={"mk_session": "household-session", "mk_admin_session": "invented"},
    ) as consumer:
        assert (await consumer.post(REISSUE, json={})).status_code == 404


@pytest.mark.asyncio
async def test_reissue_refuses_directly_when_stale_without_writing(season: None) -> None:
    async with SessionFactory() as db:
        with pytest.raises(ThemeAdminError):
            await reissue_welcome(
                db, ThemeKey.christmas, uuid.uuid4(), DEC_10, date(2026, 12, 10), SEASON_2026, 4
            )
        await db.rollback()
    assert (await _theme_row()).welcome_revision == 0


# --- Lifecycle --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_anonymisation_and_deletion_remove_acknowledgements(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    from mykhaya.routers.platform import _apply_user_anonymise

    await _signed_in_operator(admin, admin_factory)
    assert (await _reissue(admin, 0)).status_code == 200
    anonymised = await people("wr-anon")
    kept = await people("wr-kept")
    for person in (anonymised, kept):
        assert (await person.acknowledge((await person.get())["welcome"])).status_code == 200
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as other:
        deleted = await create_verified_user(other, unique_email("wr-delete"), "Deleted")
    async with SessionFactory() as db:
        db.add(
            UserSeasonalWelcomeAcknowledgement(
                user_id=deleted,
                theme_key="christmas",
                season_starts_on=SEASON_2026,
                revision=1,
                acknowledged_at=DEC_10,
            )
        )
        await db.commit()
    async with SessionFactory() as db:
        user = await db.get(User, anonymised.user_id)
        assert user is not None
        await _apply_user_anonymise(db, user)
        await db.commit()
        await db.execute(delete(User).where(User.id == deleted))
        await db.commit()
    assert await _acknowledgements(anonymised.user_id) == []
    assert await _acknowledgements(deleted) == []
    assert await _acknowledgements(kept.user_id) == [("christmas", SEASON_2026, 1)]


@pytest.mark.asyncio
async def test_acknowledgement_constraints() -> None:
    from sqlalchemy.exc import IntegrityError

    for values in (
        {"user_id": uuid.uuid4(), "revision": 1},  # no such person
        {"revision": 0},  # revision 0 lives in welcomed_at
        {"theme_key": "classic"},
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as other:
            user_id = await create_verified_user(other, unique_email("wr-constraint"), "C")
        row = {
            "user_id": user_id,
            "theme_key": "christmas",
            "season_starts_on": SEASON_2026,
            "revision": 1,
            "acknowledged_at": DEC_10,
            **values,
        }
        async with SessionFactory() as db:
            db.add(UserSeasonalWelcomeAcknowledgement(**row))
            with pytest.raises(IntegrityError):
                await db.commit()


def test_acknowledgements_are_environment_local() -> None:
    assert TABLE_CLASSIFICATIONS["user_seasonal_welcome_acknowledgements"] == "ENVIRONMENT_LOCAL"
    assert "user_seasonal_welcome_acknowledgements" in ENVIRONMENT_LOCAL_TABLES
    assert "user_seasonal_welcome_acknowledgements" not in TABLE_ORDER


@pytest.mark.asyncio
async def test_a_package_carrying_acknowledgements_is_refused() -> None:
    from mykhaya.tools.home_migration import MigrationError, validate_package

    package = _rehearsal_package(unique_email("wr-package"))
    package["data"]["user_seasonal_welcome_acknowledgements"] = [
        {
            "id": str(uuid.uuid4()),
            "user_id": package["members"][0]["id"],
            "theme_key": "christmas",
            "season_starts_on": "2026-12-01",
            "revision": 1,
            "acknowledged_at": DEC_10.isoformat(),
        }
    ]
    package["integrity_sha256"] = hashlib.sha256(_canonical_payload(package)).hexdigest()
    with pytest.raises(MigrationError):
        validate_package(package)


# --- Performance ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_acknowledgement_count_and_lookup_use_indexes() -> None:
    async with SessionFactory() as db:
        await db.execute(text("SET LOCAL enable_seqscan = off"))
        count = "\n".join(
            row[0]
            for row in (
                await db.execute(
                    text(
                        "EXPLAIN SELECT count(*) FROM user_seasonal_welcome_acknowledgements "
                        "WHERE theme_key = 'christmas' AND season_starts_on = '2026-12-01' "
                        "AND revision = 1"
                    )
                )
            ).all()
        )
        lookup = "\n".join(
            row[0]
            for row in (
                await db.execute(
                    text(
                        "EXPLAIN SELECT revision FROM user_seasonal_welcome_acknowledgements "
                        "WHERE user_id = :user_id"
                    ),
                    {"user_id": uuid.uuid4()},
                )
            ).all()
        )
    assert "ix_user_seasonal_welcome_ack_revision" in count, count
    assert "uq_user_seasonal_welcome_acknowledgement" in lookup, lookup


@pytest.mark.asyncio
async def test_original_acknowledgements_are_never_rewritten(
    season: None, people, admin: AsyncClient, admin_factory
) -> None:
    """Existing revision-0 rows, including historical ones from earlier
    seasons, are untouched by reissues and later acknowledgements."""
    await _signed_in_operator(admin, admin_factory)
    person = await people("wr-history")
    historical = datetime(2025, 12, 3, 10, tzinfo=UTC)
    async with SessionFactory() as db:
        db.add(
            UserSeasonalThemeState(
                user_id=person.user_id,
                theme_key="christmas",
                season_starts_on=date(2025, 12, 1),
                welcomed_at=historical,
            )
        )
        await db.commit()
    assert (await person.acknowledge((await person.get())["welcome"])).status_code == 200
    before = {(row.season_starts_on, row.welcomed_at) for row in await _states(person.user_id)}
    for revision in range(3):
        assert (await _reissue(admin, revision)).status_code == 200
        assert (await person.acknowledge((await person.get())["welcome"])).status_code == 200
    after = {(row.season_starts_on, row.welcomed_at) for row in await _states(person.user_id)}
    assert after == before
    assert (date(2025, 12, 1), historical) in after
    assert [revision for _, _, revision in await _acknowledgements(person.user_id)] == [1, 2, 3]
