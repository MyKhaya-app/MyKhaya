"""Location Services monitoring in the existing framework (§11.2–11.5): the
Photon synthetic check, the policy-aware effective lookup component, egress
grouping, public mapping and severity. Photon is patched; no network."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from location_support import (
    LONDON,
    fake_search,
    location_test_settings,
    reset_platform,
    set_platform,
)
from monitoring_support import clear_monitoring
from sqlalchemy import delete
from test_service_monitoring import _context, _offline_http, write_runner_heartbeat

from mykhaya.db import SessionFactory
from mykhaya.location import photon
from mykhaya.main import app
from mykhaya.models import MonitorComponent, ServiceState
from mykhaya.monitoring import checks, engine
from mykhaya.monitoring.catalogue import BY_KEY, CATALOGUE
from mykhaya.monitoring.results import CheckResult
from mykhaya.monitoring.state import component_public_impact
from mykhaya.status_aggregation import EXTERNAL_SERVICES, compute_status_snapshot


@pytest.fixture
async def location_platform() -> AsyncIterator[None]:
    await clear_monitoring()
    await set_platform(feature=True)
    yield
    await reset_platform()
    await clear_monitoring()


def test_only_the_effective_component_feeds_the_public_row() -> None:
    mapped = [item.key for item in CATALOGUE if "location_services" in item.service_keys]
    assert mapped == ["location.lookup"]
    assert BY_KEY["location.photon"].service_keys == ()
    assert EXTERNAL_SERVICES["location_services"] == "Location Services"
    for key in ("location.photon", "location.lookup"):
        definition = BY_KEY[key]
        assert definition.requires_live_validation is True
        assert definition.severity == "warning"
        assert definition.egress_path == "private"
    # warning severity: a confirmed outage is Partial, never Major.
    assert component_public_impact("unavailable", "warning") == ServiceState.partial_outage.value
    # Every pre-existing component keeps the default internet egress path.
    assert all(
        item.egress_path == "internet" for item in CATALOGUE if not item.key.startswith("location.")
    )


def test_private_route_failures_never_count_towards_egress_relabelling() -> None:
    failure = CheckResult.failure("connectivity", "unreachable")
    results = {
        "location.photon": failure,
        "provider.dvsa.connectivity": failure,
        "provider.apple.sign_in": failure,
    }
    relabelled = engine._reclassify_egress(results)
    assert all(result.category == "connectivity" for result in relabelled.values())


@pytest.mark.asyncio
async def test_photon_check_is_not_applicable_until_enabled_and_configured(
    location_platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))
    async with _offline_http() as http:
        unconfigured = await checks.check_location_photon(
            _context(http, location_test_settings(private_service_allowed_networks=None))
        )
        await set_platform(feature=True, photon_enabled=False)
        switched_off = await checks.check_location_photon(_context(http, location_test_settings()))
        await set_platform(feature=False)
        feature_off = await checks.check_location_photon(_context(http, location_test_settings()))
    for result in (unconfigured, switched_off, feature_off):
        assert result.outcome == "not_applicable"
    assert calls == []


@pytest.mark.asyncio
async def test_photon_check_verifies_content_not_just_reachability(
    location_platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))
    async with _offline_http() as http:
        healthy = await checks.check_location_photon(_context(http, location_test_settings()))
    assert healthy.outcome == "success"
    assert healthy.confidence == "verified"
    assert calls == [checks.LOCATION_FIXTURE_QUERY]

    wrong = photon.PhotonResult(
        name="London",
        address="Ontario, Canada",
        country="Canada",
        lat=42.98,
        lon=-81.24,
        precision="approximate",
        ref=None,
    )
    for patched, outcome, category in (
        (fake_search([wrong]), "failure", "unexpected_response"),
        (fake_search([]), "failure", "unexpected_response"),
        (fake_search(failure="timeout"), "failure", "timeout"),
        (fake_search(failure="connectivity"), "failure", "connectivity"),
        (fake_search(failure="http_status"), "failure", "provider_outage"),
        (fake_search(failure="malformed"), "failure", "unexpected_response"),
    ):
        monkeypatch.setattr(photon, "search", patched)
        async with _offline_http() as http:
            result = await checks.check_location_photon(_context(http, location_test_settings()))
        assert (result.outcome, result.category) == (outcome, category)
        assert "10.255" not in (result.detail or "")
    monkeypatch.setattr(photon, "search", fake_search([wrong]))
    async with _offline_http() as http:
        misplaced = await checks.check_location_photon(_context(http, location_test_settings()))
    assert misplaced.failure_severity == "degraded"


async def _primary(state: str, *, checked_ago: timedelta, confidence: str = "verified") -> None:
    async with SessionFactory() as db:
        await db.execute(delete(MonitorComponent).where(MonitorComponent.key == "location.photon"))
        definition = BY_KEY["location.photon"]
        db.add(
            MonitorComponent(
                **{
                    **engine.component_defaults(definition),
                    "state": state,
                    "confidence": confidence,
                    "last_checked_at": datetime.now(UTC) - checked_ago,
                }
            )
        )
        await db.commit()


@pytest.mark.asyncio
async def test_lookup_is_derived_from_the_primary_and_never_healthy_on_stale_evidence(
    location_platform: None,
) -> None:
    now = datetime.now(UTC)
    await write_runner_heartbeat(now)
    settings = location_test_settings()
    async with _offline_http() as http:
        context = _context(http, settings)
        await _primary("healthy", checked_ago=timedelta(seconds=30))
        assert (await checks.check_location_lookup(context)).outcome == "success"

        await _primary("unavailable", checked_ago=timedelta(seconds=30))
        outage = await checks.check_location_lookup(context)
        assert (outage.outcome, outage.failure_severity) == ("failure", "unavailable")

        await _primary("degraded", checked_ago=timedelta(seconds=30))
        assert (await checks.check_location_lookup(context)).failure_severity == "degraded"

        await _primary("healthy", checked_ago=timedelta(hours=2))
        stale = await checks.check_location_lookup(context)
        assert stale.outcome == "monitor_error"

        await _primary("unknown", checked_ago=timedelta(seconds=30))
        assert (await checks.check_location_lookup(context)).outcome == "monitor_error"

        await set_platform(feature=False)
        assert (await checks.check_location_lookup(context)).outcome == "not_applicable"


@pytest.mark.asyncio
async def test_public_status_reads_never_contact_the_provider(
    location_platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://localhost:8080"
    ) as http:
        for _ in range(3):
            await http.get("/api/v1/status")
    async with SessionFactory() as db:
        snapshot = await compute_status_snapshot(db)
    # Not yet live-validated: the row is not published at all.
    assert all(item.key != "location_services" for item in snapshot.external_services)
    assert calls == []


@pytest.mark.asyncio
async def test_the_weekly_photon_switch_only_ever_affects_the_location_row() -> None:
    """While Photon restarts for the Owner-run dataset refresh (§21.11), the
    public page must change only the Location Services row, never core
    services, and never report a platform-wide outage: without an override
    (Partial Outage on the row, overall capped at Partial), with a published
    maintenance override, and with a suppress override (no public change)."""
    from monitoring_support import seed_healthy_monitoring
    from sqlalchemy import update
    from test_platform_control_centre import create_admin

    from mykhaya.models import MonitorOverride

    await clear_monitoring()
    await seed_healthy_monitoring()
    operator = await create_admin()
    now = datetime.now(UTC)
    try:
        async with SessionFactory() as db:
            await db.execute(
                update(MonitorComponent)
                .where(MonitorComponent.key == "location.lookup")
                .values(state="unavailable", last_failure_category="connectivity")
            )
            await db.commit()

        async def snapshot():  # type: ignore[no-untyped-def]
            async with SessionFactory() as db:
                return await compute_status_snapshot(db)

        def check(result, location_state: str) -> None:  # type: ignore[no-untyped-def]
            rows = {item.key: item.state for item in result.external_services}
            assert rows["location_services"] == location_state
            assert all(item.state == "operational" for item in result.services), [
                (item.key, item.state) for item in result.services
            ]
            assert all(
                state == "operational" for key, state in rows.items() if key != "location_services"
            )
            assert result.overall not in {ServiceState.major_outage.value}

        unattended = await snapshot()
        check(unattended, ServiceState.partial_outage.value)
        assert unattended.overall == ServiceState.partial_outage.value  # capped

        for forced, expected_row, expected_overall in (
            ("maintenance", "maintenance", "maintenance"),
            (None, "operational", "operational"),
        ):
            async with SessionFactory() as db:
                await db.execute(delete(MonitorOverride))
                db.add(
                    MonitorOverride(
                        service_key="location_services",
                        forced_state=forced,
                        reason="Weekly Photon dataset refresh",
                        starts_at=now - timedelta(minutes=1),
                        expires_at=now + timedelta(hours=1),
                        created_by=operator.id,
                    )
                )
                await db.commit()
            result = await snapshot()
            check(result, expected_row)
            assert result.overall == expected_overall
    finally:
        async with SessionFactory() as db:
            await db.execute(
                delete(MonitorOverride).where(MonitorOverride.created_by == operator.id)
            )
            await db.commit()
        await clear_monitoring()
