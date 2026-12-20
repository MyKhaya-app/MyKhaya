"""PCC Settings → Location Services: roles, recent authentication, reason and
confirmation, deployment ceilings, the Owner-only private destination bounded
by the deployment allowlist (decision D-13), audit, and no household data in
responses."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Literal

import pytest
from httpx import ASGITransport, AsyncClient
from location_support import (
    SYNTHETIC_PHOTON_HOST,
    location_settings,
    reset_platform,
    set_platform,
)
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update
from test_platform_subscriptions import ADMIN_ORIGIN, admin_login
from test_platform_subscriptions import admin_factory as admin_factory  # noqa: F401
from test_platform_subscriptions import unsafe as admin_unsafe

from mykhaya.db import SessionFactory
from mykhaya.main import app
from mykhaya.models import (
    AdministrativeAuditEvent,
    PlatformAdministrator,
    PlatformRole,
    PlatformSession,
    PlatformSetting,
)

BASE = "/api/v1/platform/location-services"
REASON = "Enable private location search for the DEV pilot."
AdminFactory = Callable[[PlatformRole], Awaitable[PlatformAdministrator]]


@pytest.fixture
async def admin() -> AsyncIterator[AsyncClient]:
    await reset_platform()
    async with location_settings():
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("172.16.0.2", 44100)),
            base_url=ADMIN_ORIGIN,
            headers={"Origin": ADMIN_ORIGIN, "X-Forwarded-For": "127.0.0.1"},
        ) as value:
            yield value
    await reset_platform()


def _body(**values: object) -> dict[str, object]:
    return {"reason": REASON, "confirmed": True, "photon_enabled": True, **values}


async def _audits(
    operator: PlatformAdministrator, action: str = "location_services.settings_changed"
) -> list[AdministrativeAuditEvent]:
    async with SessionFactory() as db:
        return list(
            (
                await db.scalars(
                    select(AdministrativeAuditEvent).where(
                        AdministrativeAuditEvent.administrator_id == operator.id,
                        AdministrativeAuditEvent.action == action,
                    )
                )
            ).all()
        )


def _endpoint(**values: object) -> dict[str, object]:
    return _body(**{"photon_host": SYNTHETIC_PHOTON_HOST, "photon_port": 2322, **values})


@pytest.mark.asyncio
async def test_every_role_can_read_safe_operational_state_only(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
) -> None:
    operator = await admin_factory(PlatformRole.readonly)
    await admin_login(admin, operator)
    empty = (await admin.get(BASE)).json()
    assert empty["providers"][0]["configured"] is False
    assert empty["endpoint_problem"] == "No Photon server is configured."
    await set_platform(feature=False, photon_enabled=False)
    response = await admin.get(BASE)
    assert response.status_code == 200, response.text
    body = response.json()
    photon, geoapify = body["providers"]
    assert (photon["key"], photon["configured"], photon["enabled"]) == ("photon", True, False)
    assert (geoapify["key"], geoapify["locked"], geoapify["enabled"]) == ("geoapify", True, False)
    assert body["feature_enabled"] is False
    assert body["ceilings"]["per_actor_per_minute"] >= body["settings"]["per_actor_per_minute"]
    # The destination and the deployment allowlist are operational metadata,
    # shown like the syslog destination (decision D-13).
    assert body["settings"]["photon_host"] == SYNTHETIC_PHOTON_HOST
    assert body["endpoint_problem"] is None
    assert body["allowed_networks"] == {"status": "configured", "networks": ["10.255.0.0/24"]}
    # Never household content.
    for forbidden in ('"query"', "latitude", "address", "home_id", "location_text"):
        assert forbidden not in response.text


@pytest.mark.asyncio
async def test_only_owner_and_administrator_can_change_settings(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
) -> None:
    for role in (PlatformRole.support, PlatformRole.security, PlatformRole.readonly):
        operator = await admin_factory(role)
        await admin_login(admin, operator)
        refused = await admin_unsafe(admin, "PUT", BASE, json=_body())
        assert refused.status_code == 403, role
    operator = await admin_factory(PlatformRole.administrator)
    await admin_login(admin, operator)
    saved = await admin_unsafe(admin, "PUT", BASE, json=_body(debounce_ms=600))
    assert saved.status_code == 200, saved.text
    assert saved.json()["settings"]["photon_enabled"] is True
    assert saved.json()["settings"]["debounce_ms"] == 600
    audits = await _audits(operator)
    assert len(audits) == 1
    assert audits[0].reason == REASON
    async with SessionFactory() as db:
        row = await db.scalar(
            select(PlatformSetting).where(PlatformSetting.key == "location_services")
        )
        assert row is not None and row.value["value"]["debounce_ms"] == 600


@pytest.mark.asyncio
async def test_changes_need_recent_auth_reason_confirmation_and_respect_ceilings(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
) -> None:
    operator = await admin_factory(PlatformRole.owner)
    await admin_login(admin, operator)
    assert (await admin_unsafe(admin, "PUT", BASE, json=_body(reason="short"))).status_code == 422
    unconfirmed = {key: value for key, value in _body().items() if key != "confirmed"}
    assert (await admin_unsafe(admin, "PUT", BASE, json=unconfirmed)).status_code == 422
    over = await admin_unsafe(admin, "PUT", BASE, json=_body(per_actor_per_minute=599))
    assert over.status_code == 422
    assert "deployment limit" in over.text
    geoapify = await admin_unsafe(admin, "PUT", BASE, json=_body(geoapify_enabled=True))
    assert geoapify.status_code == 422
    out_of_bounds = await admin_unsafe(admin, "PUT", BASE, json=_body(min_query_length=1))
    assert out_of_bounds.status_code == 422

    async with SessionFactory() as db:
        await db.execute(
            update(PlatformSession)
            .where(PlatformSession.administrator_id == operator.id)
            .values(authenticated_at=datetime.now(UTC) - timedelta(hours=2))
        )
        await db.commit()
    stale = await admin_unsafe(admin, "PUT", BASE, json=_body())
    assert stale.status_code == 403
    assert await _audits(operator) == []


@pytest.mark.asyncio
async def test_anonymous_and_consumer_sessions_cannot_reach_pcc() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://localhost:8080",
        headers={"Origin": "http://localhost:8080"},
    ) as consumer:
        assert (await consumer.get(BASE)).status_code in (401, 403, 404)


@pytest.mark.asyncio
async def test_only_the_owner_can_change_the_photon_destination(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
) -> None:
    administrator = await admin_factory(PlatformRole.administrator)
    await admin_login(admin, administrator)
    refused = await admin_unsafe(admin, "PUT", BASE, json=_endpoint())
    assert refused.status_code == 403
    assert "Owner" in refused.text

    owner = await admin_factory(PlatformRole.owner)
    await admin_login(admin, owner)
    saved = await admin_unsafe(admin, "PUT", BASE, json=_endpoint())
    assert saved.status_code == 200, saved.text
    assert saved.json()["providers"][0]["configured"] is True
    changed = await _audits(owner, "location_services.destination_changed")
    assert len(changed) == 1

    # The Administrator can still tune the operational settings while keeping
    # the destination the Owner chose, and cannot clear or move it.
    await admin_login(admin, administrator)
    tuned = await admin_unsafe(admin, "PUT", BASE, json=_endpoint(debounce_ms=700))
    assert tuned.status_code == 200, tuned.text
    assert len(await _audits(administrator)) == 1
    cleared = await admin_unsafe(admin, "PUT", BASE, json=_body(photon_host=None))
    assert cleared.status_code == 403
    moved = await admin_unsafe(admin, "PUT", BASE, json=_endpoint(photon_port=2323))
    assert moved.status_code == 403
    rescheme = await admin_unsafe(admin, "PUT", BASE, json=_endpoint(photon_scheme="https"))
    assert rescheme.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "host",
    ["8.8.8.8", "127.0.0.1", "169.254.169.254", "photon.internal", "10.9.0.4"],
)
async def test_destinations_outside_the_private_allowlist_are_refused(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    host: str,
) -> None:
    owner = await admin_factory(PlatformRole.owner)
    await admin_login(admin, owner)
    refused = await admin_unsafe(admin, "PUT", BASE, json=_body(photon_host=host))
    assert refused.status_code == 422
    assert await _audits(owner, "location_services.destination_changed") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("allowlist", [None, '["not-a-network"]', '["8.8.8.0/24"]'])
async def test_a_missing_or_invalid_allowlist_refuses_any_destination(
    admin_factory: AdminFactory,  # noqa: F811
    allowlist: str | None,
) -> None:
    await reset_platform()
    async with location_settings(private_service_allowed_networks=allowlist):
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("172.16.0.2", 44100)),
            base_url=ADMIN_ORIGIN,
            headers={"Origin": ADMIN_ORIGIN, "X-Forwarded-For": "127.0.0.1"},
        ) as client:
            owner = await admin_factory(PlatformRole.owner)
            await admin_login(client, owner)
            refused = await admin_unsafe(client, "PUT", BASE, json=_endpoint())
            assert refused.status_code == 422
            assert "MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS" in refused.text
            view = (await client.get(BASE)).json()
            assert view["allowed_networks"]["status"] in ("missing", "invalid")
            assert view["allowed_networks"]["networks"] == []
    await reset_platform()


class ReleaseBStoredSettings(BaseModel):
    """A frozen copy of the stored ``location_services`` model in Release B and
    Batch 1A (``3fb4522f``), which forbids unknown fields. The original row
    must always load in it, so the application can be rolled back without
    losing or disabling the Photon settings (§21.17)."""

    model_config = ConfigDict(extra="forbid")
    photon_enabled: bool = False
    photon_scheme: Literal["http", "https"] = "http"
    photon_host: str | None = None
    photon_port: int = 2322
    min_query_length: int = 3
    debounce_ms: int = 450
    max_results: int = 5
    photon_timeout_ms: int = 1500
    per_actor_per_minute: int = 20
    per_home_per_minute: int = 60
    photon_per_second: int = 20


@pytest.mark.asyncio
async def test_saved_settings_stay_loadable_by_the_previous_release(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
) -> None:
    operator = await admin_factory(PlatformRole.owner)
    await admin_login(admin, operator)
    saved = await admin_unsafe(
        admin,
        "PUT",
        BASE,
        json=_endpoint(max_results_expanded=12, previous_locations_enabled=False, debounce_ms=500),
    )
    assert saved.status_code == 200, saved.text
    async with SessionFactory() as db:
        rows = {
            row.key: row.value
            for row in (
                await db.scalars(
                    select(PlatformSetting).where(
                        PlatformSetting.key.in_(
                            ("location_services", "location_services_extensions")
                        )
                    )
                )
            ).all()
        }
    previous_release = ReleaseBStoredSettings.model_validate(rows["location_services"]["value"])
    assert previous_release.photon_enabled is True
    assert previous_release.photon_host == SYNTHETIC_PHOTON_HOST
    assert previous_release.debounce_ms == 500
    assert rows["location_services_extensions"]["value"] == {
        "max_results_expanded": 12,
        "previous_locations_enabled": False,
    }
    view = (await admin.get(BASE)).json()["settings"]
    assert view["max_results_expanded"] == 12 and view["previous_locations_enabled"] is False


@pytest.mark.asyncio
async def test_a_save_without_the_new_fields_keeps_them(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
) -> None:
    """An older PCC page (Release B) saving through this API must not reset
    the Release B.1 settings it does not know about."""
    operator = await admin_factory(PlatformRole.owner)
    await admin_login(admin, operator)
    await admin_unsafe(admin, "PUT", BASE, json=_endpoint(max_results_expanded=9))
    older_page = await admin_unsafe(admin, "PUT", BASE, json=_endpoint(debounce_ms=700))
    assert older_page.status_code == 200
    assert older_page.json()["settings"]["max_results_expanded"] == 9
    assert older_page.json()["settings"]["debounce_ms"] == 700
