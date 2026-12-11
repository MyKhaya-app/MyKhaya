"""Location Services in Calendar: whole-event rules, the approved recurring
occurrence contract (D-8), copy, shared-calendar editors and no-op history.
Real HTTP against the real database; Photon is patched."""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta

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
from sqlalchemy import select, update
from test_calendar import unsafe
from test_calendar_recurrence_exceptions import _next_weekday_at

from mykhaya.db import SessionFactory
from mykhaya.location import photon
from mykhaya.main import app
from mykhaya.models import (
    CalendarEvent,
    CalendarEventActivity,
    CalendarEventException,
    FeatureFlag,
    FeatureKey,
    LocationMode,
)

ORIGIN = "http://localhost:8080"


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
    ) as value:
        yield value


@pytest.fixture
async def platform(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setattr(photon, "search", fake_search([LEISURE_CENTRE, LONDON]))
    await set_platform(feature=True)
    async with location_settings():
        yield
    await reset_platform()


async def _reference(client: AsyncClient, home_id: str, index: int = 0) -> str:
    response = await search(client, home_id, "riverside")
    assert response.status_code == 200, response.text
    return response.json()["results"][index]["reference"]


async def _create(client: AsyncClient, home_id: str, **fields: object) -> dict:
    # A Thursday-morning slot with a random minute: never the Tuesday 18:00
    # anchor other recurrence suites look up by occurrence_start alone.
    start = _next_weekday_at(weekday=3, hour=6) + timedelta(minutes=secrets.randbelow(60))
    body = {
        "title": "Swimming",
        "start_at": start.isoformat(),
        "end_at": (start + timedelta(hours=1)).isoformat(),
        "timezone": "UTC",
        **fields,
    }
    response = await unsafe(client, "POST", f"/api/v1/homes/{home_id}/events", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _update_body(event: dict, **overrides: object) -> dict:
    body = {
        "title": event["title"],
        "start_at": event["start_at"],
        "end_at": event["end_at"],
        "timezone": event["timezone"],
        "is_all_day": event["is_all_day"],
        "location_text": event["location_text"],
        "member_ids": [],
        "recurrence": event["recurrence"],
        "recurrence_interval": 1,
        "expected_updated_at": event["updated_at"],
    }
    body.update(overrides)
    return body


async def _patch(client: AsyncClient, home_id: str, event: dict, **overrides: object):  # type: ignore[no-untyped-def]
    return await unsafe(
        client,
        "PATCH",
        f"/api/v1/homes/{home_id}/events/{event['event_id']}",
        json=_update_body(event, **overrides),
    )


async def _occurrences(client: AsyncClient, home_id: str, start: datetime) -> list[dict]:
    listed = await client.get(
        f"/api/v1/homes/{home_id}/events",
        params={
            "start_at": (start - timedelta(days=1)).isoformat(),
            "end_at": (start + timedelta(weeks=4)).isoformat(),
        },
    )
    assert listed.status_code == 200, listed.text
    return sorted(listed.json()["items"], key=lambda item: item["start_at"])


async def _activity_count(event_id: str) -> int:
    async with SessionFactory() as db:
        return len(
            (
                await db.scalars(
                    select(CalendarEventActivity).where(
                        CalendarEventActivity.event_id == uuid.UUID(event_id)
                    )
                )
            ).all()
        )


@pytest.mark.asyncio
async def test_series_edits_keep_rename_and_replace_the_place_correctly(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    event = await _create(
        client,
        home_id,
        location_intent="select",
        location_selection=await _reference(client, home_id),
    )
    place = event["location_snapshot"]
    assert place["name"] == "Riverside Leisure Centre"

    # Editing an unrelated field (legacy client: no intent) keeps the place.
    retitled = (await _patch(client, home_id, event, title="Swim club")).json()
    assert retitled["location_snapshot"] == place

    # An explicit rename keeps the place under the new label.
    renamed = (
        await _patch(client, home_id, retitled, location_text="Lane 3", location_intent="unchanged")
    ).json()
    assert (renamed["location_text"], renamed["location_snapshot"]) == ("Lane 3", place)

    # A legacy client that changes the label drops the stale place.
    legacy = (await _patch(client, home_id, renamed, location_text="Somewhere else")).json()
    assert legacy["location_snapshot"] is None

    # Choosing a different place replaces it; clearing removes everything.
    picked = (
        await _patch(
            client,
            home_id,
            legacy,
            location_text=None,
            location_intent="select",
            location_selection=await _reference(client, home_id, 1),
        )
    ).json()
    assert picked["location_text"] == "London"
    cleared = (await _patch(client, home_id, picked, location_intent="clear")).json()
    assert (cleared["location_text"], cleared["location_snapshot"]) == (None, None)


@pytest.mark.asyncio
async def test_a_no_op_save_records_no_history(client: AsyncClient, platform: None) -> None:
    home_id = await owner_with_home(client)
    event = await _create(
        client,
        home_id,
        location_intent="select",
        location_selection=await _reference(client, home_id),
    )
    before = await _activity_count(event["event_id"])
    unchanged = await _patch(client, home_id, event, location_intent="unchanged")
    assert unchanged.status_code == 200
    assert unchanged.json()["updated_at"] == event["updated_at"]
    assert await _activity_count(event["event_id"]) == before


@pytest.mark.asyncio
async def test_recurring_occurrences_inherit_replace_clear_and_reset(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    series = await _create(
        client,
        home_id,
        recurrence="weekly",
        recurrence_interval=1,
        location_intent="select",
        location_selection=await _reference(client, home_id),
    )
    start = datetime.fromisoformat(series["start_at"])
    first, second, third, fourth = (await _occurrences(client, home_id, start))[:4]
    place = series["location_snapshot"]
    assert all(item["location_snapshot"] == place for item in (first, second, third, fourth))

    def occurrence_edit(occurrence: dict, **fields: object) -> dict:
        return _update_body(
            occurrence,
            scope="occurrence",
            occurrence_start=occurrence["occurrence_start"],
            **fields,
        )

    async def edit(occurrence: dict, **fields: object):  # type: ignore[no-untyped-def]
        return await unsafe(
            client,
            "PATCH",
            f"/api/v1/homes/{home_id}/events/{series['event_id']}",
            json=occurrence_edit(occurrence, **fields),
        )

    # An untouched location on an otherwise-edited occurrence inherits.
    moved = (await edit(second, title="Swimming (late)", location_intent="unchanged")).json()
    assert moved["location_snapshot"] == place
    assert moved["location_mode"] == "inherit"

    # A rename copies the series place into a replacement, with no search.
    renamed = (await edit(third, location_text="Pool, lane 3", location_intent="unchanged")).json()
    assert (renamed["location_mode"], renamed["location_text"]) == ("replace", "Pool, lane 3")
    assert renamed["location_snapshot"] == place

    # Explicit clear shows no location for that occurrence only.
    cleared = (await edit(fourth, location_intent="clear")).json()
    assert cleared["location_mode"] == "clear"
    assert (cleared["location_text"], cleared["location_snapshot"]) == (None, None)

    # A later series change flows to inheriting occurrences only.
    await _patch(client, home_id, series, location_text="New pool", location_intent="manual")
    after = await _occurrences(client, home_id, start)
    by_start = {item["occurrence_start"]: item for item in after}
    assert by_start[second["occurrence_start"]]["location_text"] == "New pool"
    assert by_start[second["occurrence_start"]]["location_snapshot"] is None
    assert by_start[third["occurrence_start"]]["location_text"] == "Pool, lane 3"
    assert by_start[third["occurrence_start"]]["location_snapshot"] == place
    assert by_start[fourth["occurrence_start"]]["location_text"] is None

    # Reset to series restores inheritance and clears the exception's fields.
    reset = (await edit(by_start[fourth["occurrence_start"]], location_intent="reset")).json()
    assert (reset["location_mode"], reset["location_text"]) == ("inherit", "New pool")
    async with SessionFactory() as db:
        row = await db.scalar(
            select(CalendarEventException).where(
                CalendarEventException.event_id == uuid.UUID(series["event_id"]),
                CalendarEventException.occurrence_start
                == datetime.fromisoformat(fourth["occurrence_start"]),
            )
        )
        assert row is not None
        assert (row.location_mode, row.location_text, row.location_snapshot) == (
            LocationMode.inherit,
            None,
            None,
        )


@pytest.mark.asyncio
async def test_explicit_clear_is_refused_until_location_search_is_enabled(
    client: AsyncClient,
) -> None:
    await reset_platform()
    home_id = await owner_with_home(client)
    series = await _create(
        client, home_id, recurrence="weekly", recurrence_interval=1, location_text="Pool"
    )
    start = datetime.fromisoformat(series["start_at"])
    second = (await _occurrences(client, home_id, start))[1]
    refused = await unsafe(
        client,
        "PATCH",
        f"/api/v1/homes/{home_id}/events/{series['event_id']}",
        json=_update_body(
            second,
            scope="occurrence",
            occurrence_start=second["occurrence_start"],
            location_intent="clear",
        ),
    )
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "location_change_invalid"


@pytest.mark.asyncio
async def test_legacy_occurrence_edits_keep_their_previous_meaning(
    client: AsyncClient,
) -> None:
    await reset_platform()
    home_id = await owner_with_home(client)
    series = await _create(
        client, home_id, recurrence="weekly", recurrence_interval=1, location_text="Pool"
    )
    start = datetime.fromisoformat(series["start_at"])
    second, third = (await _occurrences(client, home_id, start))[1:3]

    async def legacy_edit(occurrence: dict, location: str | None):  # type: ignore[no-untyped-def]
        return await unsafe(
            client,
            "PATCH",
            f"/api/v1/homes/{home_id}/events/{series['event_id']}",
            json=_update_body(
                occurrence,
                title="Moved",
                location_text=location,
                scope="occurrence",
                occurrence_start=occurrence["occurrence_start"],
            ),
        )

    blank = (await legacy_edit(second, None)).json()
    # NULL still means "use the series location" for an older client.
    assert (blank["location_mode"], blank["location_text"]) == ("inherit", "Pool")
    other = (await legacy_edit(third, "Hall")).json()
    assert (other["location_mode"], other["location_text"]) == ("replace", "Hall")


@pytest.mark.asyncio
async def test_legacy_exception_rows_read_as_replacements(client: AsyncClient) -> None:
    """A row an older API wrote during deployment carries the server default
    'inherit' with its own label; it must keep showing that label."""
    await reset_platform()
    home_id = await owner_with_home(client)
    series = await _create(
        client, home_id, recurrence="weekly", recurrence_interval=1, location_text="Pool"
    )
    start = datetime.fromisoformat(series["start_at"])
    second = (await _occurrences(client, home_id, start))[1]
    await unsafe(
        client,
        "PATCH",
        f"/api/v1/homes/{home_id}/events/{series['event_id']}",
        json=_update_body(
            second,
            location_text="Hall",
            scope="occurrence",
            occurrence_start=second["occurrence_start"],
        ),
    )
    async with SessionFactory() as db:
        await db.execute(
            update(CalendarEventException)
            .where(CalendarEventException.event_id == uuid.UUID(series["event_id"]))
            .values(location_mode=LocationMode.inherit)
        )
        await db.commit()
    shown = {item["occurrence_start"]: item for item in await _occurrences(client, home_id, start)}[
        second["occurrence_start"]
    ]
    assert (shown["location_text"], shown["location_mode"]) == ("Hall", "replace")


@pytest.mark.asyncio
async def test_copy_carries_the_place_without_a_search(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    home_id = await owner_with_home(client)
    source = await _create(
        client,
        home_id,
        location_intent="select",
        location_selection=await _reference(client, home_id),
    )
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))
    target_day = (datetime.fromisoformat(source["start_at"]) + timedelta(days=7)).date()
    copied = await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/events/{source['event_id']}/copy",
        json={"destinations": [{"date": target_day.isoformat()}]},
    )
    assert copied.status_code == 201, copied.text
    item = copied.json()["items"][0]
    assert item["location_snapshot"] == source["location_snapshot"]
    assert calls == []


@pytest.mark.asyncio
async def test_shared_calendar_editors_keep_manual_entry_only(
    client: AsyncClient, platform: None
) -> None:
    from test_calendar import create_verified_user
    from test_calendar_sharing import _accept_as, _create_home_with_calendar, unique_email

    owner_email = unique_email("loc-owner")
    manager_email = unique_email("loc-manager")
    await create_verified_user(client, owner_email, "Owner")
    home_id, calendar_id = await _create_home_with_calendar(client, "Location Home")
    async with SessionFactory() as db:
        flag = await db.scalar(
            select(FeatureFlag).where(FeatureFlag.key == FeatureKey.location_search)
        )
        assert flag is not None and flag.enabled
    event = await _create(
        client,
        home_id,
        calendar_id=calendar_id,
        location_intent="select",
        location_selection=await _reference(client, home_id),
    )
    share = (
        await unsafe(
            client,
            "POST",
            f"/api/v1/homes/{home_id}/calendar-shares",
            json={
                "calendar_id": calendar_id,
                "recipient_email": manager_email,
                "permission": "manage",
            },
        )
    ).json()
    manager = await _accept_as(manager_email, "Manager", share["id"])
    try:
        path = f"/api/v1/calendar-shares/{share['id']}/events/{event['event_id']}"
        body = {
            "title": event["title"],
            "start_at": event["start_at"],
            "end_at": event["end_at"],
            "timezone": event["timezone"],
            "is_all_day": False,
            "location_text": event["location_text"],
            "expected_updated_at": event["updated_at"],
        }
        # Search is never accepted on the shared-editor path.
        refused = await unsafe(manager, "PATCH", path, json={**body, "location_intent": "select"})
        assert refused.status_code == 422
        # Unchanged label: the Home's place is kept.
        kept = await unsafe(manager, "PATCH", path, json={**body, "title": "Swim gala"})
        assert kept.status_code == 200, kept.text
        assert kept.json()["location_snapshot"] == event["location_snapshot"]
        # Changed label: manual text, the stale place is dropped.
        changed = await unsafe(
            manager,
            "PATCH",
            path,
            json={
                **body,
                "title": "Swim gala",
                "location_text": "Other pool",
                "expected_updated_at": kept.json()["updated_at"],
            },
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["location_snapshot"] is None
    finally:
        await manager.__aexit__(None, None, None)
    async with SessionFactory() as db:
        stored = await db.get(CalendarEvent, uuid.UUID(event["event_id"]))
        assert stored is not None and stored.location_snapshot is None


async def _suggestions(client: AsyncClient, home_id: str, q: str = "Swim") -> list[dict]:
    response = await client.get(f"/api/v1/homes/{home_id}/event-suggestions", params={"q": q})
    assert response.status_code == 200, response.text
    return response.json()["items"]


@pytest.mark.asyncio
async def test_previous_event_reuse_carries_the_place_through_a_server_held_reference(
    client: AsyncClient, platform: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LOC-009: reusing a previous event keeps its chosen place. The place is
    re-read from the source event the caller may view and handed back as a
    selection reference bound to the same person and Home, so saving it goes
    through the normal selection path and never trusts client coordinates."""
    home_id = await owner_with_home(client)
    source = await _create(
        client,
        home_id,
        title="Swimming lesson",
        location_text="Riverside pool",
        location_intent="select",
        location_selection=await _reference(client, home_id),
    )
    calls: list[str] = []
    monkeypatch.setattr(photon, "search", fake_search([LONDON], calls=calls))

    (suggestion,) = await _suggestions(client, home_id)
    assert suggestion["source_event_id"] == source["event_id"]
    assert suggestion["location_text"] == "Riverside pool"
    assert suggestion["location_snapshot"] == source["location_snapshot"]
    reference = suggestion["location_selection"]
    assert isinstance(reference, str) and reference

    reused = await _create(
        client,
        home_id,
        title=suggestion["title"],
        location_text=suggestion["location_text"],
        location_intent="select",
        location_selection=reference,
    )
    assert reused["location_text"] == "Riverside pool"
    assert reused["location_snapshot"] == source["location_snapshot"]
    assert calls == []  # no provider search was needed

    # The reference is bound to this Home: another Home cannot use it.
    other_home = await owner_with_home(client, "Other reuse")
    refused = await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{other_home}/events",
        json={
            "title": "Swimming lesson",
            "start_at": source["start_at"],
            "end_at": source["end_at"],
            "timezone": "UTC",
            "location_text": "Riverside pool",
            "location_intent": "select",
            "location_selection": reference,
        },
    )
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "location_selection_expired"


@pytest.mark.asyncio
async def test_reuse_offers_no_place_while_location_search_is_off(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    await _create(
        client,
        home_id,
        title="Swimming club",
        location_text="Riverside pool",
        location_intent="select",
        location_selection=await _reference(client, home_id),
    )
    await set_platform(feature=False)
    (suggestion,) = await _suggestions(client, home_id)
    assert suggestion["location_text"] == "Riverside pool"  # the label still reuses
    assert suggestion["location_snapshot"] is None
    assert suggestion["location_selection"] is None


@pytest.mark.asyncio
async def test_reuse_of_an_event_without_a_place_carries_the_label_only(
    client: AsyncClient, platform: None
) -> None:
    home_id = await owner_with_home(client)
    await _create(client, home_id, title="Swimming gala", location_text="Town baths")
    (suggestion,) = await _suggestions(client, home_id)
    assert suggestion["location_text"] == "Town baths"
    assert (suggestion["location_snapshot"], suggestion["location_selection"]) == (None, None)


@pytest.mark.asyncio
async def test_re_editing_the_same_occurrence_returns_the_values_just_saved(
    client: AsyncClient,
) -> None:
    """Regression (spec §20.3): a second edit of the same occurrence used to
    return the first edit's values, because the upsert's RETURNING row was
    served from the session identity map. The database was always right; the
    response was not. Location search stays off, so this is the legacy path
    every Home uses."""
    home_id = await owner_with_home(client)
    series = await _create(
        client, home_id, recurrence="weekly", recurrence_interval=1, location_text="Pool"
    )
    start = datetime.fromisoformat(series["start_at"])
    occurrence = (await _occurrences(client, home_id, start))[1]

    async def edit(current: dict, **fields: object) -> dict:
        response = await unsafe(
            client,
            "PATCH",
            f"/api/v1/homes/{home_id}/events/{series['event_id']}",
            json=_update_body(
                current,
                scope="occurrence",
                occurrence_start=occurrence["occurrence_start"],
                **fields,
            ),
        )
        assert response.status_code == 200, response.text
        return response.json()

    first = await edit(occurrence, title="Swimming (first)", location_text="Pool A")
    assert (first["title"], first["location_text"]) == ("Swimming (first)", "Pool A")
    second = await edit(first, title="Swimming (second)", location_text="Pool B")
    assert (second["title"], second["location_text"]) == ("Swimming (second)", "Pool B")
    third = await edit(second, title="Swimming (third)", location_text="Pool C")
    assert (third["title"], third["location_text"]) == ("Swimming (third)", "Pool C")

    # The response matches what a fresh read returns.
    listed = {item["occurrence_start"]: item for item in await _occurrences(client, home_id, start)}
    stored = listed[occurrence["occurrence_start"]]
    assert (stored["title"], stored["location_text"]) == ("Swimming (third)", "Pool C")
    assert stored["updated_at"] == third["updated_at"]
