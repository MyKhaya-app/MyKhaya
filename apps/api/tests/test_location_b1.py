"""Location Services Release B.1 (docs/architecture/location-services.md §21):
country-aware search, expanded results, the postcode fallback, previously
used locations with their permission rules, and Photon dataset freshness.
Photon is never contacted (the adapter is patched)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from location_support import (
    LEISURE_CENTRE,
    LONDON,
    fake_search,
    location_settings,
    owner_with_home,
    reset_platform,
    set_platform,
)
from sqlalchemy import delete, select, update
from test_calendar import unsafe

from mykhaya.db import SessionFactory
from mykhaya.location import dataset, photon
from mykhaya.main import app
from mykhaya.models import (
    CalendarEvent,
    CalendarEventException,
    HomeCalendar,
    LocationMode,
    PlatformSetting,
    User,
)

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


def _results(n: int) -> list[photon.PhotonResult]:
    return [
        photon.PhotonResult(
            name=f"Place {i}",
            address=f"{i} High Street",
            country="United Kingdom",
            lat=51.0 + i / 100,
            lon=-0.1,
            precision="exact",
            ref=f"N{i}",
        )
        for i in range(n)
    ]


async def _search(client: AsyncClient, home_id: str, **body: object):  # type: ignore[no-untyped-def]
    return await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/calendar/locations/search",
        json={"query": "high street", **body},
    )


async def _event(client: AsyncClient, home_id: str, title: str, **extra: object) -> dict:
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=3)
    response = await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/events",
        json={
            "title": title,
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(hours=1)).isoformat(),
            "timezone": "UTC",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _previous(client: AsyncClient, home_id: str, query: str = ""):  # type: ignore[no-untyped-def]
    return await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/calendar/locations/previous",
        json={"query": query},
    )


# --- Country-aware search (D-16) and language (D-18) -------------------------------


@pytest.mark.asyncio
async def test_search_defaults_to_the_persons_country_in_english(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    params: list[dict] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], params=params))
    home_id = await owner_with_home(client)  # registered with GB
    response = await _search(client, home_id)
    assert response.status_code == 200, response.text
    assert response.json()["country"] == {"code": "GB", "name": "United Kingdom"}
    assert params[-1]["country_code"] == "GB" and params[-1]["lang"] == "en"
    availability = await client.get(f"/api/v1/homes/{home_id}/calendar/locations/availability")
    assert availability.json()["preferred_country"] == {"code": "GB", "name": "United Kingdom"}


@pytest.mark.asyncio
async def test_a_per_search_country_or_worldwide_never_changes_the_preference(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    params: list[dict] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], params=params))
    home_id = await owner_with_home(client)
    fr = await _search(client, home_id, scope="country", country_code="fr")
    assert fr.status_code == 200 and fr.json()["country"]["code"] == "FR"
    assert params[-1]["country_code"] == "FR"
    world = await _search(client, home_id, scope="worldwide")
    assert world.status_code == 200 and world.json()["country"] is None
    assert params[-1]["country_code"] is None
    assert (await client.get("/api/v1/users/me")).json()["country_code"] == "GB"
    for bad in ({"scope": "country"}, {"scope": "country", "country_code": "ZZ"}):
        assert (await _search(client, home_id, **bad)).status_code == 422


@pytest.mark.asyncio
async def test_accounts_without_a_country_search_worldwide(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    params: list[dict] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], params=params))
    home_id = await owner_with_home(client)
    me = (await client.get("/api/v1/users/me")).json()
    async with SessionFactory() as db:
        await db.execute(
            update(User).where(User.id == uuid.UUID(me["id"])).values(country_code=None)
        )
        await db.commit()
    response = await _search(client, home_id)
    assert response.json()["country"] is None and params[-1]["country_code"] is None


# --- Expanded results (D-17) ------------------------------------------------------


@pytest.mark.asyncio
async def test_initial_search_shows_five_and_detects_more_with_one_extra(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    params: list[dict] = []
    monkeypatch.setattr(photon, "search", fake_search(_results(20), params=params))
    home_id = await owner_with_home(client)
    first = (await _search(client, home_id)).json()
    assert len(first["results"]) == 5 and first["more_available"] is True
    assert params[-1]["limit"] == 6
    more = (await _search(client, home_id, expanded=True)).json()
    assert len(more["results"]) == 15 and more["more_available"] is False
    assert params[-1]["limit"] == 15


@pytest.mark.asyncio
async def test_no_more_when_photon_has_only_five(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(photon, "search", fake_search(_results(5)))
    home_id = await owner_with_home(client)
    body = (await _search(client, home_id)).json()
    assert len(body["results"]) == 5 and body["more_available"] is False


@pytest.mark.asyncio
async def test_expanded_results_respect_the_deployment_ceiling(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    params: list[dict] = []
    monkeypatch.setattr(photon, "search", fake_search(_results(30), params=params))
    await set_platform(feature=True, max_results_expanded=20)
    try:
        async with location_settings(location_max_expanded_results=8):
            home_id = await owner_with_home(client)
            body = (await _search(client, home_id, expanded=True)).json()
            assert len(body["results"]) == 8 and params[-1]["limit"] == 8
    finally:
        await reset_platform()


# --- Postcode-only results (finding F-3) -------------------------------------------


def test_postcode_only_features_are_kept_not_dropped() -> None:
    feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-0.1419, 51.5014]},
        "properties": {"postcode": "SW1A 1AA", "country": "United Kingdom", "type": "other"},
    }
    result = photon.normalise_feature(feature)
    assert result is not None and result.name == "SW1A 1AA"


@pytest.mark.asyncio
async def test_adapter_sends_country_and_language_only_when_given() -> None:
    seen: list[httpx.QueryParams] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params)
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await photon.search(http, "http://10.255.0.9:2322", "x", limit=6, timeout_seconds=1)
        await photon.search(
            http,
            "http://10.255.0.9:2322",
            "x",
            limit=6,
            timeout_seconds=1,
            country_code="GB",
            lang="en",
        )
    assert "countrycode" not in seen[0] and "lang" not in seen[0]
    assert seen[1]["countrycode"] == "GB" and seen[1]["lang"] == "en"


# --- Previously used locations (§21.5) ----------------------------------------------


@pytest.mark.asyncio
async def test_recent_and_matching_previous_locations_dedupe_and_rank(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    await _event(client, home_id, "Swim 1", location_text="Riverside Leisure Centre")
    await _event(client, home_id, "Swim 2", location_text="riverside  leisure centre")
    await _event(client, home_id, "Dentist", location_text="12 Mill Lane, Ashby")
    await _event(client, home_id, "Nan", location_text="Grandma's house")
    recent = (await _previous(client, home_id)).json()["items"]
    labels = [item["label"] for item in recent]
    assert len(labels) == 3  # the two Riverside spellings collapse into one
    assert labels[0] == "Grandma's house"  # most recent first
    assert all(item["kind"] == "manual" and item["name"] is None for item in recent)
    match = (await _previous(client, home_id, "mill")).json()["items"]
    assert [item["label"] for item in match] == ["12 Mill Lane, Ashby"]
    assert "latitude" not in match[0]
    wildcard = (await _previous(client, home_id, "%")).json()["items"]
    assert wildcard == []  # LIKE wildcards are matched literally


@pytest.mark.asyncio
async def test_previous_locations_include_single_occurrence_replacements(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    event = await _event(client, home_id, "Football", location_text="Main Pitch")
    me = uuid.UUID((await client.get("/api/v1/users/me")).json()["id"])
    async with SessionFactory() as db:
        db.add(
            CalendarEventException(
                event_id=uuid.UUID(event.get("event_id") or event["id"]),
                group_id=uuid.UUID(home_id),
                created_by=me,
                occurrence_start=datetime.now(UTC) + timedelta(days=10),
                location_text="Away Ground, Hill Road",
                location_mode=LocationMode.replacement,
                start_at=datetime.now(UTC) + timedelta(days=10),
                end_at=datetime.now(UTC) + timedelta(days=10, hours=1),
            )
        )
        await db.commit()
    items = (await _previous(client, home_id, "hill road")).json()["items"]
    assert items and items[0]["source_exception_id"] is not None


@pytest.mark.asyncio
async def test_previous_locations_never_cross_homes_or_private_calendars(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    await _event(client, home_id, "Mine", location_text="Secret Allotment")
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as other:
        other_home = await owner_with_home(other, "Other owner")
        assert (await _previous(other, other_home, "allotment")).json()["items"] == []
        # Another Home's id is refused outright.
        assert (await _previous(other, home_id, "allotment")).status_code in {403, 404}


@pytest.mark.asyncio
async def test_deleted_events_drop_out_and_their_places_are_refused(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    event = await _event(client, home_id, "Gone", location_text="Old Venue")
    event_id = event.get("event_id") or event["id"]
    async with SessionFactory() as db:
        await db.execute(
            update(CalendarEvent)
            .where(CalendarEvent.id == uuid.UUID(event_id))
            .values(deleted_at=datetime.now(UTC))
        )
        await db.commit()
    assert (await _previous(client, home_id, "old venue")).json()["items"] == []
    select_response = await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/calendar/locations/previous/select",
        json={"source_event_id": event_id},
    )
    assert select_response.status_code == 404


@pytest.mark.asyncio
async def test_a_previous_place_is_reused_by_reference_and_rechecked_on_save(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(photon, "search", fake_search([LEISURE_CENTRE]))
    home_id = await owner_with_home(client)
    found = (await _search(client, home_id, query="riverside")).json()["results"][0]
    source = await _event(
        client,
        home_id,
        "Swim",
        location_text="Swimming",
        location_intent="select",
        location_selection=found["reference"],
    )
    source_id = source.get("event_id") or source["id"]
    items = (await _previous(client, home_id, "swim")).json()["items"]
    assert items[0]["kind"] == "place" and items[0]["name"] == "Riverside Leisure Centre"
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([], calls=calls))
    chosen = await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/calendar/locations/previous/select",
        json={"source_event_id": source_id},
    )
    assert chosen.status_code == 200, chosen.text
    reference = chosen.json()["reference"]
    assert calls == []  # no provider search to reuse a place
    # The source disappears before the save: the reference is refused.
    async with SessionFactory() as db:
        await db.execute(
            update(CalendarEvent)
            .where(CalendarEvent.id == uuid.UUID(source_id))
            .values(deleted_at=datetime.now(UTC))
        )
        await db.commit()
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=5)
    refused = await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/events",
        json={
            "title": "Swim again",
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(hours=1)).isoformat(),
            "timezone": "UTC",
            "location_text": "Swimming",
            "location_intent": "select",
            "location_selection": reference,
        },
    )
    assert refused.status_code == 422
    assert "no longer available" in refused.text


@pytest.mark.asyncio
async def test_manual_previous_locations_have_no_place_to_select(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    event = await _event(client, home_id, "Nan", location_text="Grandma's house")
    response = await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/calendar/locations/previous/select",
        json={"source_event_id": event.get("event_id") or event["id"]},
    )
    assert response.status_code == 404  # manual text is reused as text, never as a place


@pytest.mark.asyncio
async def test_previous_locations_work_with_photon_off_but_not_with_the_switch_off(
    client: AsyncClient,
) -> None:
    await set_platform(feature=True, photon_enabled=False)
    try:
        async with location_settings():
            home_id = await owner_with_home(client)
            await _event(client, home_id, "Club", location_text="Scout Hut")
            assert (await _previous(client, home_id, "scout")).json()["items"]
        await set_platform(feature=True, previous_locations_enabled=False)
        async with location_settings():
            assert (await _previous(client, home_id, "scout")).status_code == 404
    finally:
        await reset_platform()


@pytest.mark.asyncio
async def test_other_members_personal_calendar_locations_stay_private(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    me = (await client.get("/api/v1/users/me")).json()
    other_user = User(email=f"other-{uuid.uuid4().hex}@example.com", display_name="Other")
    async with SessionFactory() as db:
        db.add(other_user)
        await db.flush()
        personal = HomeCalendar(
            group_id=uuid.UUID(home_id),
            name="Their Personal",
            owner_user_id=other_user.id,
            is_primary=False,
        )
        db.add(personal)
        await db.flush()
        start = datetime.now(UTC) + timedelta(days=4)
        db.add(
            CalendarEvent(
                group_id=uuid.UUID(home_id),
                calendar_id=personal.id,
                title="Private",
                start_at=start,
                end_at=start + timedelta(hours=1),
                location_text="Private Clinic",
                created_by=other_user.id,
            )
        )
        await db.commit()
    assert (await _previous(client, home_id, "clinic")).json()["items"] == []
    assert me["id"]


# --- Dataset freshness (D-20) -----------------------------------------------------


def test_freshness_thresholds_and_unknown() -> None:
    now = datetime(2026, 12, 14, 12, tzinfo=UTC)
    fresh = now.isoformat()

    def status(days: int) -> str:
        record = {
            "data_date": (now - timedelta(days=days)).date().isoformat(),
            "last_success_at": fresh,
        }
        return dataset.classify(record, now)["status"]

    assert [status(d) for d in (0, 14, 15, 30, 31)] == [
        "current",
        "current",
        "aging",
        "aging",
        "stale",
    ]
    assert dataset.classify(None, now)["status"] == "unknown"
    assert dataset.classify({"data_date": "garbage"}, now)["status"] == "unknown"
    old = {
        "data_date": now.date().isoformat(),
        "last_success_at": (now - timedelta(days=2)).isoformat(),
    }
    assert dataset.classify(old, now)["unconfirmed"] is True


def test_status_date_parsing() -> None:
    assert (
        str(dataset.data_date_from_status({"import_date": "2026-12-08T03:00:00Z"})) == "2026-12-08"
    )
    assert (
        str(dataset.data_date_from_status({"status": "Ok", "data_date": "2026-12-01"}))
        == "2026-12-01"
    )
    assert dataset.data_date_from_status({"status": "Ok"}) is None
    assert dataset.data_date_from_status(["not", "a", "dict"]) is None


@pytest.mark.asyncio
async def test_status_is_read_at_most_every_six_hours_and_never_raises() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"status": "Ok", "import_date": "2026-12-08T00:00:00Z"})

    async with SessionFactory() as db:
        await db.execute(delete(PlatformSetting).where(PlatformSetting.key == dataset.SETTING_KEY))
        await db.commit()
    now = datetime(2026, 12, 14, 12, tzinfo=UTC)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await dataset.refresh_if_due(
            SessionFactory, http, "http://10.255.0.9:2322", now=now, timeout_seconds=1
        )
        await dataset.refresh_if_due(
            SessionFactory,
            http,
            "http://10.255.0.9:2322",
            now=now + timedelta(hours=5),
            timeout_seconds=1,
        )
        await dataset.refresh_if_due(
            SessionFactory,
            http,
            "http://10.255.0.9:2322",
            now=now + timedelta(hours=7),
            timeout_seconds=1,
        )
    assert calls == ["/status", "/status"]
    async with SessionFactory() as db:
        row = await db.scalar(
            select(PlatformSetting).where(PlatformSetting.key == dataset.SETTING_KEY)
        )
        assert row is not None and row.value["data_date"] == "2026-12-08"
        await db.execute(delete(PlatformSetting).where(PlatformSetting.key == dataset.SETTING_KEY))
        await db.commit()

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    async with httpx.AsyncClient(transport=httpx.MockTransport(broken)) as http:
        await dataset.refresh_if_due(
            SessionFactory, http, "http://10.255.0.9:2322", now=now, timeout_seconds=1
        )
    async with SessionFactory() as db:
        row = await db.scalar(
            select(PlatformSetting).where(PlatformSetting.key == dataset.SETTING_KEY)
        )
        assert row is not None and row.value["last_failure_category"] == "connectivity"
        assert dataset.classify(row.value, now)["status"] == "unknown"
        await db.execute(delete(PlatformSetting).where(PlatformSetting.key == dataset.SETTING_KEY))
        await db.commit()
