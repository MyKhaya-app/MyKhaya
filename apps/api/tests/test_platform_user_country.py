"""Owner-approved limited PCC visibility of the personal Country or region
preference (Location Services Release B.1, §21.17): shown read-only on the PCC
user detail under the existing role checks; never editable there; never shown
to other household members or on public endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from test_journey import create_verified_user
from test_journey import unsafe as consumer_unsafe
from test_platform_control_centre import create_admin, login
from test_platform_control_centre import unsafe as admin_unsafe
from test_platform_lifecycle_archive import admin_client_instance, consumer_client, create_home

from mykhaya.models import PlatformRole


@pytest.mark.asyncio
async def test_pcc_user_detail_shows_the_country_read_only() -> None:
    suffix = datetime.now(UTC).strftime("%H%M%S%f")
    async with consumer_client() as person, admin_client_instance() as admin:
        await create_verified_user(person, f"pcc-country-{suffix}@example.com", "Country Person")
        user_id = (await person.get("/api/v1/users/me")).json()["id"]
        changed = await consumer_unsafe(
            person, "PUT", "/api/v1/users/me/country", json={"country_code": "ZA"}
        )
        assert changed.status_code == 200

        operator = await create_admin(PlatformRole.support)
        await login(admin, operator)
        detail = await admin.get(f"/api/v1/platform/users/{user_id}")
        assert detail.status_code == 200
        assert detail.json()["country_code"] == "ZA"

        # No PCC route changes a person's country on their behalf.
        for method in ("PUT", "PATCH", "POST"):
            attempt = await admin_unsafe(
                admin,
                method,
                f"/api/v1/platform/users/{user_id}/country",
                json={"country_code": "GB"},
            )
            assert attempt.status_code in {404, 405}
        assert (await person.get("/api/v1/users/me")).json()["country_code"] == "ZA"


@pytest.mark.asyncio
async def test_pcc_user_detail_needs_an_authorised_operator() -> None:
    suffix = datetime.now(UTC).strftime("%H%M%S%f")
    async with consumer_client() as person, admin_client_instance() as admin:
        await create_verified_user(person, f"pcc-country-auth-{suffix}@example.com", "Person")
        user_id = (await person.get("/api/v1/users/me")).json()["id"]
        # A consumer session is not a PCC session.
        assert (await person.get(f"/api/v1/platform/users/{user_id}")).status_code in {
            401,
            403,
            404,
        }
        operator = await create_admin(PlatformRole.readonly)
        await login(admin, operator)
        assert (await admin.get(f"/api/v1/platform/users/{user_id}")).status_code == 403


@pytest.mark.asyncio
async def test_household_members_and_public_endpoints_never_see_it() -> None:
    suffix = datetime.now(UTC).strftime("%H%M%S%f")
    async with consumer_client() as owner:
        await create_verified_user(owner, f"pcc-country-home-{suffix}@example.com", "Owner")
        await consumer_unsafe(owner, "PUT", "/api/v1/users/me/country", json={"country_code": "NZ"})
        home_id = await create_home(owner, "Country Privacy Home")
        members = await owner.get(f"/api/v1/groups/{home_id}/members")
        assert members.status_code == 200
        assert "country_code" not in members.text
        public = await owner.get("/api/v1/public/signup-state")
        assert '"NZ"' not in public.text
