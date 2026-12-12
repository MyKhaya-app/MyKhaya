"""Private Photon adapter: strict parsing, bounds, failure categories, and the
query never reaching logs. Uses httpx.MockTransport; no network."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from mykhaya.location import photon

BASE = "http://10.255.0.9:2322"


def feature(**props: object) -> dict:
    coordinates = props.pop("coordinates", [-1.5492, 53.7997])
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": coordinates},
        "properties": props,
    }


def collection(*features: dict) -> dict:
    return {"type": "FeatureCollection", "features": list(features)}


def client_for(handler) -> httpx.AsyncClient:  # type: ignore[no-untyped-def]
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)


@pytest.mark.asyncio
async def test_search_uses_the_fixed_path_and_normalises_results() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json=collection(
                feature(
                    name="Riverside Leisure Centre",
                    housenumber="1",
                    street="River Lane",
                    city="Leeds",
                    postcode="LS1 1AA",
                    country="United Kingdom",
                    osm_type="W",
                    osm_id=123,
                    osm_key="leisure",
                ),
                feature(
                    name="Leeds", type="city", country="United Kingdom", coordinates=[-1.54, 53.8]
                ),
            ),
        )

    async with client_for(handler) as client:
        outcome = await photon.search(client, BASE, "riverside leeds", limit=5, timeout_seconds=1.5)
    assert outcome.ok
    assert seen[0].url.path == "/api"
    assert seen[0].url.params["q"] == "riverside leeds"
    assert seen[0].url.params["limit"] == "5"
    first, second = outcome.results
    assert first.name == "Riverside Leisure Centre"
    assert first.address == "1 River Lane, Leeds, LS1 1AA, United Kingdom"
    assert (first.lat, first.lon, first.precision, first.ref) == (53.7997, -1.5492, "exact", "W123")
    assert second.precision == "approximate"


@pytest.mark.asyncio
async def test_untrusted_fields_are_bounded_and_invalid_features_skipped() -> None:
    long_name = "<script>" + "x" * 500
    body = collection(
        feature(name=long_name, extent=[1, 2, 3, 4], url="https://evil.example"),
        feature(name="Out of range", coordinates=[0, 95]),
        feature(name="Not a number", coordinates=["0", "51"]),
        feature(name="Boolean", coordinates=[True, False]),
        {"type": "Feature", "geometry": {"type": "Polygon"}, "properties": {"name": "Shape"}},
        feature(),  # no name at all
        "not a feature",
    )

    async with client_for(lambda request: httpx.Response(200, json=body)) as client:
        outcome = await photon.search(client, BASE, "anything", limit=5, timeout_seconds=1.5)
    assert outcome.ok
    assert len(outcome.results) == 1
    assert len(outcome.results[0].name) == 200
    assert outcome.results[0].ref is None


@pytest.mark.asyncio
async def test_results_are_capped_at_the_requested_limit() -> None:
    body = collection(*[feature(name=f"Place {index}") for index in range(10)])
    async with client_for(lambda request: httpx.Response(200, json=body)) as client:
        outcome = await photon.search(client, BASE, "place", limit=3, timeout_seconds=1.5)
    assert [item.name for item in outcome.results] == ["Place 0", "Place 1", "Place 2"]


@pytest.mark.parametrize(
    ("response", "category"),
    [
        (httpx.Response(500, json={}), "http_status"),
        (httpx.Response(302, headers={"Location": "https://evil.example/api"}), "http_status"),
        (httpx.Response(200, content=b"not json"), "malformed"),
        (httpx.Response(200, json={"type": "Feature"}), "malformed"),
        (httpx.Response(200, json={"type": "FeatureCollection", "features": {}}), "malformed"),
        (httpx.Response(200, content=b" " * (photon.MAX_RESPONSE_BYTES + 1)), "oversized"),
    ],
)
@pytest.mark.asyncio
async def test_bad_responses_are_typed_failures(response: httpx.Response, category: str) -> None:
    async with client_for(lambda request: response) as client:
        outcome = await photon.search(client, BASE, "q", limit=5, timeout_seconds=1.5)
    assert outcome.failure == category
    assert outcome.results == []


@pytest.mark.asyncio
async def test_network_failures_are_typed_and_never_raise() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with client_for(timeout) as client:
        assert (
            await photon.search(client, BASE, "q", limit=5, timeout_seconds=1.5)
        ).failure == "timeout"
    async with client_for(refused) as client:
        assert (
            await photon.search(client, BASE, "q", limit=5, timeout_seconds=1.5)
        ).failure == "connectivity"


@pytest.mark.asyncio
async def test_the_query_never_reaches_logs(caplog: pytest.LogCaptureFixture) -> None:
    secret_query = "14 Secret Refuge Road"
    caplog.set_level(logging.DEBUG)
    async with client_for(lambda request: httpx.Response(200, json=collection())) as client:
        await photon.search(client, BASE, secret_query, limit=5, timeout_seconds=1.5)
    async with client_for(lambda request: httpx.Response(500)) as client:
        await photon.search(client, BASE, secret_query, limit=5, timeout_seconds=1.5)
    assert logging.getLogger("httpx").level == logging.WARNING
    rendered = json.dumps([record.getMessage() for record in caplog.records])
    assert "Secret" not in rendered and "Refuge" not in rendered
