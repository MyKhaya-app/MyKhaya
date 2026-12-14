"""Personal Country or region preference (Location Services Release B.1,
Batch 1A; docs/architecture/location-services.md §21.15, D-24 to D-28 and
conditions C-1 to C-8).

Registration through Apple, Google, native redemption, a Home invitation and
the Founding Beta is covered next to each path's own tests
(test_apple_recovery.py, test_google_recovery.py, test_native_external_auth.py,
test_signup_commercial_intent.py, test_founding_beta_availability.py)."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from test_child_login import _child_login, _configure_login, _make_home_with_child, new_client
from test_support_tickets import create_home, create_verified_user, unique_email, unsafe

from mykhaya.countries import COUNTRY_CODES, normalise_country_code
from mykhaya.db import SessionFactory
from mykhaya.main import app
from mykhaya.models import Membership, User

ORIGIN = "http://localhost:8080"
PASSWORD = "Correct horse battery staple!"


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as value:
        yield value


async def _stored(email: str) -> str | None:
    async with SessionFactory() as db:
        user = await db.scalar(select(User).where(User.email == email))
        assert user is not None
        return user.country_code


async def _register(client: AsyncClient, email: str, **extra: object):
    return await unsafe(
        client,
        "POST",
        "/api/v1/auth/register",
        json={"email": email, "display_name": "Country Tester", "password": PASSWORD, **extra},
    )


# --- Dataset and validation -----------------------------------------------------


def test_dataset_holds_every_officially_assigned_code_once() -> None:
    assert len(COUNTRY_CODES) == 249
    assert all(re.fullmatch(r"[A-Z]{2}", code) for code in COUNTRY_CODES)
    # Spot checks across the list, including codes Driveway's curated list omits.
    assert {"GB", "IE", "US", "FR", "AQ", "XK"} & COUNTRY_CODES == {"GB", "IE", "US", "FR", "AQ"}


def test_normalisation() -> None:
    assert normalise_country_code(" gb ") == "GB"
    assert normalise_country_code("") is None
    assert normalise_country_code(None) is None
    for bad in ("UK", "ZZ", "XK", "GBR", "1A"):
        with pytest.raises(ValueError):
            normalise_country_code(bad)


# --- Frontend/API compatibility ----------------------------------------------------


@pytest.mark.asyncio
async def test_signup_state_advertises_country_support(client: AsyncClient) -> None:
    """Clients offer, and send, the optional country only when the API says it
    accepts it, so a newer web build never sends it to an older API."""
    response = await client.get("/api/v1/public/signup-state")
    assert response.status_code == 200
    assert response.json()["country_preference_supported"] is True


@pytest.mark.asyncio
async def test_registration_without_the_field_is_unchanged_for_older_clients(
    client: AsyncClient,
) -> None:
    """The exact pre-B.1 request body still succeeds (older web or native
    builds after a forward deployment)."""
    email = unique_email("country-old-client")
    response = await unsafe(
        client,
        "POST",
        "/api/v1/auth/register",
        json={"email": email, "display_name": "Old Client", "password": PASSWORD},
    )
    assert response.status_code == 202
    assert await _stored(email) is None


# --- Registration (email and password) -------------------------------------------


@pytest.mark.asyncio
async def test_email_registration_stores_a_chosen_country(client: AsyncClient) -> None:
    email = unique_email("country-reg")
    response = await _register(client, email, country_code="nz")
    assert response.status_code == 202, response.text
    assert await _stored(email) == "NZ"


@pytest.mark.asyncio
async def test_email_registration_without_a_country_is_not_set(client: AsyncClient) -> None:
    """Older clients omit the field; nothing is inferred and nothing defaults to GB."""
    email = unique_email("country-none")
    assert (await _register(client, email)).status_code == 202
    assert await _stored(email) is None
    explicit_null = unique_email("country-null")
    assert (await _register(client, explicit_null, country_code=None)).status_code == 202
    assert await _stored(explicit_null) is None


@pytest.mark.asyncio
async def test_email_registration_refuses_an_unknown_country_and_creates_nothing(
    client: AsyncClient,
) -> None:
    for bad in ("ZZ", "United Kingdom", 44):
        email = unique_email("country-bad")
        response = await _register(client, email, country_code=bad)
        assert response.status_code == 422, (bad, response.text)
        async with SessionFactory() as db:
            assert await db.scalar(select(User).where(User.email == email)) is None


@pytest.mark.asyncio
async def test_registering_again_never_changes_an_existing_accounts_country(
    client: AsyncClient,
) -> None:
    email = unique_email("country-existing")
    assert (await _register(client, email, country_code="GB")).status_code == 202
    again = await _register(client, email, country_code="FR")
    # Identical public answer (no account discovery), and the stored value stays.
    assert again.status_code == 202
    assert await _stored(email) == "GB"


# --- Profile: read, set, change, clear (C-1) ----------------------------------------


@pytest.mark.asyncio
async def test_set_change_and_clear_through_the_profile(client: AsyncClient) -> None:
    email = unique_email("country-profile")
    await create_verified_user(client, email, "Profile Tester")
    me = await client.get("/api/v1/users/me")
    assert me.status_code == 200 and me.json()["country_code"] is None

    for value, expected in (("gb", "GB"), ("FR", "FR"), (None, None)):
        response = await unsafe(
            client, "PUT", "/api/v1/users/me/country", json={"country_code": value}
        )
        assert response.status_code == 200, response.text
        assert response.json()["country_code"] == expected
        assert (await client.get("/api/v1/users/me")).json()["country_code"] == expected
        assert await _stored(email) == expected


@pytest.mark.asyncio
async def test_invalid_updates_are_refused_and_change_nothing(client: AsyncClient) -> None:
    email = unique_email("country-invalid")
    await create_verified_user(client, email, "Invalid Tester")
    assert (
        await unsafe(client, "PUT", "/api/v1/users/me/country", json={"country_code": "IE"})
    ).status_code == 200
    for body in (
        {"country_code": "ZZ"},
        {"country_code": "IRL"},
        {"country_code": 1},
        {},  # the field is required on this endpoint; use null to clear
        {"country_code": "IE", "user_id": str(uuid.uuid4())},  # no mass assignment
    ):
        response = await unsafe(client, "PUT", "/api/v1/users/me/country", json=body)
        assert response.status_code == 422, (body, response.text)
    assert await _stored(email) == "IE"


@pytest.mark.asyncio
async def test_anonymous_requests_are_refused(client: AsyncClient) -> None:
    response = await unsafe(client, "PUT", "/api/v1/users/me/country", json={"country_code": "GB"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_one_person_cannot_change_another_persons_country() -> None:
    async with (
        AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as first,
        AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as second,
    ):
        first_email, second_email = unique_email("country-a"), unique_email("country-b")
        await create_verified_user(first, first_email, "First")
        await create_verified_user(second, second_email, "Second")
        await unsafe(first, "PUT", "/api/v1/users/me/country", json={"country_code": "DE"})
        await unsafe(second, "PUT", "/api/v1/users/me/country", json={"country_code": "ES"})
        assert await _stored(first_email) == "DE"
        assert await _stored(second_email) == "ES"


# --- Personal, independent of Home membership (C-8) ---------------------------------


@pytest.mark.asyncio
async def test_preference_is_personal_and_unaffected_by_homes(client: AsyncClient) -> None:
    email = unique_email("country-homes")
    await create_verified_user(client, email, "Homes Tester")
    await unsafe(client, "PUT", "/api/v1/users/me/country", json={"country_code": "CA"})
    first_home = await create_home(client, "Country Home One")
    # Changing it applies to the person, not to a Home; creating a Home
    # neither sets nor changes it.
    assert (await client.get("/api/v1/users/me")).json()["country_code"] == "CA"
    members = await client.get(f"/api/v1/groups/{first_home}/members")
    assert members.status_code == 200
    assert "country_code" not in members.text


# --- Managed child accounts (C-7) -------------------------------------------------


@pytest.mark.asyncio
async def test_managed_child_sessions_are_refused_server_side(client: AsyncClient) -> None:
    suffix = uuid.uuid4().hex[:10]
    group_id, membership_id, home_code = await _make_home_with_child(client, suffix)
    configured = await _configure_login(
        client, group_id, membership_id, enabled=True, username="kid", pin="4242"
    )
    assert configured.status_code == 200, configured.text
    child = await new_client()
    try:
        assert (await _child_login(child, home_code, "kid", "4242")).status_code == 200
        me = await child.get("/api/v1/users/me")
        assert me.json()["principal_type"] == "managed_child"
        assert me.json()["country_code"] is None
        refused = await unsafe(
            child, "PUT", "/api/v1/users/me/country", json={"country_code": "GB"}
        )
        assert refused.status_code == 403
    finally:
        await child.aclose()
    async with SessionFactory() as db:
        membership = await db.get(Membership, uuid.UUID(membership_id))
        assert membership is not None
        child_user = await db.get(User, membership.user_id)
        assert child_user is not None and child_user.country_code is None
        # Even a value written directly (never possible through the API) is
        # cleared when the child is removed and anonymised.
        child_user.country_code = "GB"
        await db.commit()
        child_user_id = child_user.id
    removed = await unsafe(
        client,
        "DELETE",
        f"/api/v1/groups/{group_id}/children/{membership_id}",
        json={"confirmed": True, "reason": "Test cleanup"},
    )
    assert removed.status_code == 204, removed.text
    async with SessionFactory() as db:
        user = await db.get(User, child_user_id)
        assert user is not None and user.country_code is None


# --- Anonymisation (C-6) ---------------------------------------------------------


@pytest.mark.asyncio
async def test_user_anonymisation_clears_the_preference(client: AsyncClient) -> None:
    from mykhaya.routers.platform import _apply_user_anonymise

    email = unique_email("country-anon")
    user_id = await create_verified_user(client, email, "Anon Tester")
    await unsafe(client, "PUT", "/api/v1/users/me/country", json={"country_code": "AU"})
    async with SessionFactory() as db:
        user = await db.get(User, user_id)
        assert user is not None and user.country_code == "AU"
        await _apply_user_anonymise(db, user)
        await db.commit()
    async with SessionFactory() as db:
        user = await db.get(User, user_id)
        assert user is not None and user.country_code is None


# --- Database constraint ------------------------------------------------------------


@pytest.mark.asyncio
async def test_database_rejects_a_malformed_code() -> None:
    async with SessionFactory() as db:
        db.add(User(email=unique_email("country-db"), display_name="DB", country_code="gb"))
        with pytest.raises(IntegrityError):
            await db.commit()


def _load_migration_0143():
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "migrations" / "versions"
    spec = importlib.util.spec_from_file_location(
        "migration_0143", path / "0143_user_country_code.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.asyncio
async def test_migration_downgrade_guard_refuses_while_preferences_exist() -> None:
    """0143's downgrade must refuse over populated rows unless explicitly
    authorised (C-2). The guard's count runs against the real database; the
    schema operations are recorded, not executed (the application role is
    rightly not the table owner). The real upgrade/downgrade DDL is proven
    by the migration smoke run as the migrator role."""
    module = _load_migration_0143()

    class RecordingOp:
        def __init__(self, bind: object) -> None:
            self.bind = bind
            self.calls: list[str] = []

        def get_bind(self) -> object:
            return self.bind

        def drop_constraint(self, name: str, table: str) -> None:
            self.calls.append(f"drop_constraint {table}.{name}")

        def drop_column(self, table: str, column: str) -> None:
            self.calls.append(f"drop_column {table}.{column}")

    def run(sync_connection, authorised: bool) -> tuple[str, list[str]]:
        recorder = RecordingOp(sync_connection)
        original_op, original_authorised = module.op, module._loss_authorised
        module.op, module._loss_authorised = recorder, (lambda: authorised)
        try:
            module.downgrade()
            return "downgraded", recorder.calls
        except RuntimeError as exc:
            return str(exc), recorder.calls
        finally:
            module.op, module._loss_authorised = original_op, original_authorised

    async with SessionFactory() as db:
        connection = await db.connection()
        populated_before = await db.scalar(
            text("SELECT count(*) FROM users WHERE country_code IS NOT NULL")
        )
        if not populated_before:
            # No preferences: the downgrade may proceed without authorisation.
            outcome, calls = await connection.run_sync(run, False)
            assert outcome == "downgraded" and "drop_column users.country_code" in calls
        db.add(User(email=unique_email("country-guard"), display_name="Guard", country_code="GB"))
        await db.flush()
        refused, calls = await connection.run_sync(run, False)
        assert "Refusing to downgrade 0143_user_country_code" in refused
        assert "allow_country_preference_loss=true" in refused
        assert calls == []  # nothing dropped
        allowed, calls = await connection.run_sync(run, True)
        assert allowed == "downgraded"
        assert calls == [
            "drop_constraint users.ck_users_country_code_format",
            "drop_column users.country_code",
        ]
        await db.rollback()


def test_downgrade_authorisation_reads_the_explicit_alembic_argument() -> None:
    module = _load_migration_0143()

    class Context:
        def __init__(self, value: str | None) -> None:
            self.value = value

        def get_x_argument(self, as_dictionary: bool = False) -> dict[str, str]:
            return {} if self.value is None else {module.AUTHORISATION_ARGUMENT: self.value}

    original = module.context
    try:
        for value, expected in ((None, False), ("false", False), ("yes", False), ("TRUE", True)):
            module.context = Context(value)
            assert module._loss_authorised() is expected, value
    finally:
        module.context = original


# --- Location Services is the only new consumer --------------------------------------


def test_only_approved_modules_read_or_write_the_user_preference() -> None:
    """Guards D-24 to D-28's scope: no other module (Driveway, Budget, Meal
    Plans, billing, pricing, legal) may start using the person's country.
    Vehicle country codes are a different field and are unaffected."""
    root = Path(__file__).resolve().parents[1] / "mykhaya"
    # Vehicle country codes (Driveway) are a different field and do not match.
    pattern = re.compile(r"\b(?:user|auth\.user|User)\.country_code\b")
    allowed = {
        "models.py",
        "routers/auth.py",
        "routers/users.py",
        "routers/platform.py",
        "routers/children.py",
    }
    users = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    }
    assert users <= allowed, users - allowed
