"""Location search API: availability, permissions, feature gating, rate
limits, circuit breaker, and server-held selection references. Photon is
never contacted (``mykhaya.location.photon.search`` is patched)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from location_support import (
    LEISURE_CENTRE,
    LONDON,
    fake_search,
    location_settings,
    owner_with_home,
    reset_platform,
    search,
    set_platform,
)
from sqlalchemy import select
from test_calendar import unsafe

from mykhaya.db import SessionFactory
from mykhaya.location import photon
from mykhaya.location import service as location_service
from mykhaya.main import app
from mykhaya.models import CalendarEvent, FeatureKey, FeatureOverride

ORIGIN = "http://localhost:8080"


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as value:
        yield value


@pytest.fixture
async def platform() -> AsyncIterator[None]:
    await set_platform(feature=True)
    async with location_settings():
        yield
    await reset_platform()


async def _event(client: AsyncClient, home_id: str, **location: object) -> dict:
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=2)
    response = await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/events",
        json={
            "title": "Swimming",
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(hours=1)).isoformat(),
            "timezone": "UTC",
            **location,
        },
    )
    return {"status": response.status_code, "body": response.json()}


@pytest.mark.asyncio
async def test_availability_reports_tunables_without_contacting_the_provider(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))
    home_id = await owner_with_home(client)
    response = await client.get(f"/api/v1/homes/{home_id}/calendar/locations/availability")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert (body["min_query_length"], body["debounce_ms"], body["max_results"]) == (3, 450, 5)
    assert body["coverage"] == "worldwide"
    assert body["attribution"][0]["url"] == "https://www.openstreetmap.org/copyright"
    assert "10.255" not in response.text  # the private endpoint is never disclosed
    assert calls == []


@pytest.mark.asyncio
async def test_search_returns_references_not_trusted_coordinates(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LEISURE_CENTRE, LONDON], calls=calls))
    home_id = await owner_with_home(client)
    response = await search(client, home_id, "  riverside   leisure ")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "ok"
    assert calls == ["riverside leisure"]
    first = body["results"][0]
    assert first["name"] == "Riverside Leisure Centre"
    assert first["precision"] == "exact"
    assert len(first["reference"]) >= 20
    assert "provider" not in first and "ref" not in first


@pytest.mark.asyncio
async def test_no_results_and_short_queries_are_distinct_from_outages(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([], calls=calls))
    home_id = await owner_with_home(client)
    empty = await search(client, home_id, "nowhere at all")
    assert empty.status_code == 200
    assert empty.json() == {
        "state": "no_results",
        "results": [],
        "attribution": empty.json()["attribution"],
        "retry_after": None,
        "more_available": False,
        "country": {"code": "GB", "name": "United Kingdom"},
    }
    short = await search(client, home_id, "ab")
    assert short.status_code == 422
    assert short.json()["detail"]["code"] == "query_too_short"
    assert calls == ["nowhere at all"]


@pytest.mark.asyncio
async def test_search_is_refused_without_membership_feature_or_configuration(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))
    home_id = await owner_with_home(client)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as stranger:
        other_home = await owner_with_home(stranger, "Stranger")
        cross = await search(stranger, home_id, "london")
        assert cross.status_code in (403, 404)
        anonymous_client = AsyncClient(
            transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        )
        async with anonymous_client as anonymous:
            assert (await search(anonymous, other_home, "london")).status_code in (401, 403)

    # A Home opted out of the feature.
    async with SessionFactory() as db:
        db.add(
            FeatureOverride(
                feature_key=FeatureKey.location_search,
                group_id=uuid.UUID(home_id),
                enabled=False,
            )
        )
        await db.commit()
    assert (await search(client, home_id, "london")).status_code == 404

    # The platform switch off: even a fresh Home cannot search.
    fresh = await owner_with_home(client, "Fresh")
    await set_platform(feature=False)
    assert (await search(client, fresh, "london")).status_code == 404
    availability = await client.get(f"/api/v1/homes/{fresh}/calendar/locations/availability")
    assert availability.json()["available"] is False

    # Feature on, provider switched off in PCC: nothing is sent.
    await set_platform(feature=True, photon_enabled=False)
    off = await search(client, fresh, "london")
    assert off.status_code == 503
    assert off.json()["state"] == "unavailable"
    assert calls == []


@pytest.mark.asyncio
async def test_unconfigured_endpoint_never_contacts_any_provider(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))
    await set_platform(feature=True)
    try:
        # The stored destination is outside this deployment's allowlist.
        async with location_settings(private_service_allowed_networks='["10.9.0.0/24"]'):
            home_id = await owner_with_home(client)
            response = await search(client, home_id, "london")
            assert response.status_code == 503
            assert calls == []
    finally:
        await reset_platform()


@pytest.mark.asyncio
async def test_rate_limits_and_circuit_breaker_contain_provider_traffic(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))
    await set_platform(feature=True, per_actor_per_minute=2)
    try:
        async with location_settings():
            home_id = await owner_with_home(client)
            assert (await search(client, home_id, "london one")).status_code == 200
            assert (await search(client, home_id, "london two")).status_code == 200
            limited = await search(client, home_id, "london three")
            assert limited.status_code == 429
            assert limited.headers["Retry-After"] == "60"
            assert len(calls) == 2

        await set_platform(feature=True)
        failing: list[str] = []
        monkeypatch.setattr(photon, "search", fake_search(failure="timeout", calls=failing))
        async with location_settings():
            home_id = await owner_with_home(client, "Breaker")
            for _ in range(3):
                assert (await search(client, home_id, "london")).status_code == 503
            # Open: the next search is refused without contacting Photon.
            assert (await search(client, home_id, "london")).status_code == 503
            assert len(failing) == 3
            assert location_service.photon_circuit().state() == "open"
    finally:
        await reset_platform()


@pytest.mark.asyncio
async def test_a_new_photon_destination_starts_with_a_fresh_circuit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision D-13: the Owner repointing Photon in PCC takes effect on the
    next search (no restart), and the old server's failures do not keep the
    new one blocked."""
    destinations: list[str] = []

    async def failing_then_working(  # type: ignore[no-untyped-def]
        client, base_url, query, *, limit, timeout_seconds, **_filters
    ):
        destinations.append(base_url)
        if base_url.endswith(":2322"):
            return photon.PhotonOutcome([], "timeout", 42)
        return photon.PhotonOutcome([LONDON], None, 42)

    monkeypatch.setattr(photon, "search", failing_then_working)
    await set_platform(feature=True)
    try:
        async with location_settings():
            home_id = await owner_with_home(client, "Repointed")
            for _ in range(4):
                assert (await search(client, home_id, "london")).status_code == 503
            assert location_service.photon_circuit().state() == "open"
            assert len(destinations) == 3
            await set_platform(feature=True, photon_port=2323)
            moved = await search(client, home_id, "london")
            assert moved.status_code == 200, moved.text
            assert destinations[-1] == "http://10.255.0.9:2323"
            assert location_service.photon_circuit().state() == "closed"
    finally:
        await reset_platform()


@pytest.mark.asyncio
async def test_selections_are_bound_to_the_person_and_home(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(photon, "search", fake_search([LEISURE_CENTRE]))
    home_id = await owner_with_home(client)
    reference = (await search(client, home_id, "riverside")).json()["results"][0]["reference"]

    saved = await _event(client, home_id, location_intent="select", location_selection=reference)
    assert saved["status"] == 201, saved
    assert saved["body"]["location_text"] == "Riverside Leisure Centre"
    snapshot = saved["body"]["location_snapshot"]
    assert snapshot["latitude"] == pytest.approx(53.7997)
    assert snapshot["attribution"][0]["text"] == "© OpenStreetMap contributors"
    # A retried save resolves the same place again (not consumed).
    again = await _event(client, home_id, location_intent="select", location_selection=reference)
    assert again["status"] == 201

    # Another Home of the same person cannot use it.
    second_home = await unsafe(client, "POST", "/api/v1/groups", json={"name": "Second"})
    second_id = second_home.json()["id"]
    async with SessionFactory() as db:
        db.add(
            FeatureOverride(
                feature_key=FeatureKey.calendar, group_id=uuid.UUID(second_id), enabled=True
            )
        )
        await db.commit()
    elsewhere = await _event(
        client, second_id, location_intent="select", location_selection=reference
    )
    assert elsewhere["status"] == 422
    assert elsewhere["body"]["detail"]["code"] == "location_selection_expired"

    # Unknown or forged references never resolve.
    forged = await _event(
        client, home_id, location_intent="select", location_selection="forged-reference"
    )
    assert forged["status"] == 422

    # Client-sent coordinates are not accepted at all.
    coordinates = await _event(
        client, home_id, location_text="Somewhere", location_snapshot={"lat": 1, "lon": 2}
    )
    assert coordinates["status"] == 422

    async with SessionFactory() as db:
        stored = await db.scalar(
            select(CalendarEvent).where(CalendarEvent.id == uuid.UUID(saved["body"]["event_id"]))
        )
        assert stored is not None and stored.location_snapshot is not None
        assert set(stored.location_snapshot) == {
            "v",
            "provider",
            "name",
            "address",
            "lat",
            "lon",
            "precision",
            "ref",
            "attribution",
            "selected_at",
        }


@pytest.mark.asyncio
async def test_another_person_cannot_use_my_selection(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(photon, "search", fake_search([LEISURE_CENTRE]))
    home_id = await owner_with_home(client)
    reference = (await search(client, home_id, "riverside")).json()["results"][0]["reference"]
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as other:
        other_home = await owner_with_home(other, "Other")
        stolen = await _event(
            other, other_home, location_intent="select", location_selection=reference
        )
        assert stolen["status"] == 422


@pytest.mark.asyncio
async def test_select_is_refused_when_the_feature_is_off_but_manual_entry_works(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await reset_platform()
    home_id = await owner_with_home(client)
    refused = await _event(client, home_id, location_intent="select", location_selection="x" * 24)
    assert refused["status"] == 409
    manual = await _event(
        client, home_id, location_text="Grandma's house", location_intent="manual"
    )
    assert manual["status"] == 201
    assert manual["body"]["location_text"] == "Grandma's house"
    assert manual["body"]["location_snapshot"] is None
    legacy = await _event(client, home_id, location_text="Leisure centre")
    assert legacy["status"] == 201
    assert legacy["body"]["location_snapshot"] is None
