"""Shared helpers for the Location Services tests.

Photon is never contacted: tests patch ``mykhaya.location.photon.search`` (or
use ``httpx.MockTransport`` against the adapter directly). The stored PCC
destination is a synthetic private address that is never dialled, inside a
synthetic private service network allowlist (decision D-13).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from httpx import AsyncClient
from sqlalchemy import delete, select, update
from test_calendar import create_verified_user, unsafe

from mykhaya.config import Settings, get_settings
from mykhaya.db import SessionFactory
from mykhaya.location import photon
from mykhaya.location import service as location_service
from mykhaya.main import app
from mykhaya.models import FeatureFlag, FeatureKey, FeatureOverride, PlatformSetting

SYNTHETIC_PHOTON_HOST = "10.255.0.9"
SYNTHETIC_PHOTON_PORT = 2322
SYNTHETIC_PHOTON_URL = f"http://{SYNTHETIC_PHOTON_HOST}:{SYNTHETIC_PHOTON_PORT}"
SYNTHETIC_ALLOWED_NETWORKS = '["10.255.0.0/24"]'

LONDON = photon.PhotonResult(
    name="London",
    address="England, United Kingdom",
    country="United Kingdom",
    lat=51.5073,
    lon=-0.1277,
    precision="approximate",
    ref="R65606",
)
LEISURE_CENTRE = photon.PhotonResult(
    name="Riverside Leisure Centre",
    address="1 River Lane, Leeds, LS1 1AA, United Kingdom",
    country="United Kingdom",
    lat=53.7997,
    lon=-1.5492,
    precision="exact",
    ref="W123",
)


def location_test_settings(**overrides: Any) -> Settings:
    return get_settings().model_copy(
        update={"private_service_allowed_networks": SYNTHETIC_ALLOWED_NETWORKS, **overrides}
    )


@asynccontextmanager
async def location_settings(**overrides: Any) -> AsyncIterator[Settings]:
    settings = location_test_settings(**overrides)
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        yield settings
    finally:
        app.dependency_overrides.pop(get_settings, None)


async def set_platform(*, feature: bool, photon_enabled: bool = True, **values: Any) -> None:
    async with SessionFactory() as db:
        await db.execute(
            update(FeatureFlag)
            .where(FeatureFlag.key == FeatureKey.location_search)
            .values(enabled=feature)
        )
        await db.execute(
            delete(PlatformSetting).where(
                PlatformSetting.key.in_(("location_services", "location_services_extensions"))
            )
        )
        db.add(
            PlatformSetting(
                key="location_services",
                value={
                    "value": {
                        "photon_enabled": photon_enabled,
                        "photon_host": SYNTHETIC_PHOTON_HOST,
                        "photon_port": SYNTHETIC_PHOTON_PORT,
                        **values,
                    }
                },
            )
        )
        await db.commit()


async def reset_platform() -> None:
    async with SessionFactory() as db:
        await db.execute(
            update(FeatureFlag)
            .where(FeatureFlag.key == FeatureKey.location_search)
            .values(enabled=False)
        )
        await db.execute(
            delete(PlatformSetting).where(
                PlatformSetting.key.in_(("location_services", "location_services_extensions"))
            )
        )
        await db.execute(
            delete(FeatureOverride).where(FeatureOverride.feature_key == FeatureKey.location_search)
        )
        await db.commit()
    location_service._photon_circuit = location_service.CircuitBreaker()
    location_service._photon_circuit_endpoint = None


async def owner_with_home(client: AsyncClient, name: str = "Location owner") -> str:
    email = f"location-{uuid.uuid4().hex[:10]}@example.com"
    await create_verified_user(client, email, name)
    group = await unsafe(client, "POST", "/api/v1/groups", json={"name": f"{name} Home"})
    assert group.status_code == 201, group.text
    home_id = group.json()["id"]
    async with SessionFactory() as db:
        db.add(
            FeatureOverride(
                feature_key=FeatureKey.calendar, group_id=uuid.UUID(home_id), enabled=True
            )
        )
        await db.commit()
    return home_id


def fake_search(
    results: list[photon.PhotonResult] | None = None,
    failure: photon.FailureCategory | None = None,
    calls: list[str] | None = None,
    params: list[dict[str, Any]] | None = None,
) -> Callable[..., Any]:
    async def search(  # type: ignore[no-untyped-def]
        client, base_url, query, *, limit, timeout_seconds, country_code=None, lang=None
    ):
        assert base_url == SYNTHETIC_PHOTON_URL
        if calls is not None:
            calls.append(query)
        if params is not None:
            params.append({"limit": limit, "country_code": country_code, "lang": lang})
        return photon.PhotonOutcome(list(results or [])[:limit], failure, 42)

    return search


async def search(client: AsyncClient, home_id: str, query: str):  # type: ignore[no-untyped-def]
    return await unsafe(
        client,
        "POST",
        f"/api/v1/homes/{home_id}/calendar/locations/search",
        json={"query": query},
    )


async def flag_row() -> FeatureFlag:
    async with SessionFactory() as db:
        row = await db.scalar(
            select(FeatureFlag).where(FeatureFlag.key == FeatureKey.location_search)
        )
        assert row is not None
        return row
