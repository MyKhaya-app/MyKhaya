"""Safe defaults required while importing the API test application."""

import os  # noqa: I001


# Tests must never depend on a production secret or a developer's .env file.
# This value only satisfies Settings validation; it is not used outside tests.
os.environ.setdefault("MYKHAYA_SECRET_KEY", "test-only-secret-key-never-used-in-production-1234")
os.environ.setdefault(
    "MYKHAYA_TRUSTED_HOSTS",
    '["localhost", "127.0.0.1", "api", "api.localhost", "admin.localhost", "status.localhost"]',
)
os.environ.setdefault(
    "MYKHAYA_CORS_ORIGINS",
    '["http://localhost:8080", "http://admin.localhost:8080"]',
)
# Pytest must be independent of a developer's compose/.env file. In
# particular, the hosted-style admin URL used by a local shell must not leak
# into the isolated test settings and create a false CORS configuration error.
os.environ["MYKHAYA_ADMIN_URL"] = "http://admin.localhost:8080"


from collections.abc import AsyncIterator  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402


@pytest_asyncio.fixture(autouse=True, scope="session")
async def configured_legal_test_baseline() -> AsyncIterator[None]:
    """Provide a valid non-gating functional configuration for ordinary tests.

    The production default is fail-closed when a required purpose is missing.
    Most unrelated API tests create users without exercising legal acceptance,
    so the shared test database assigns the migrated Terms and Privacy document
    IDs but marks those seeded draft documents non-gating. The published
    Founding Beta document is also assigned because beta journey tests resolve
    its acceptance policy through the functional-purpose assignment. Legal-
    specific tests replace assignments with their own immutable IDs and restore
    this baseline.
    """
    from sqlalchemy import delete, select

    from mykhaya.db import SessionFactory
    from mykhaya.models import LegalDocument, LegalDocumentAssignment

    async with SessionFactory() as db:
        baseline = (
            await db.scalars(
                select(LegalDocument).where(
                    LegalDocument.key.in_(["terms", "privacy", "founding_beta_terms"])
                )
            )
        ).all()
        await db.execute(delete(LegalDocumentAssignment))
        for document in baseline:
            document.archived_at = None
            document.acceptance_required = document.key == "founding_beta_terms"
            db.add(
                LegalDocumentAssignment(
                    purpose=document.key,
                    document_id=document.id,
                )
            )
        await db.commit()
    yield


@pytest_asyncio.fixture(autouse=True, scope="session")
async def location_test_data_removed_after_session() -> AsyncIterator[None]:
    """Leave the shared test database downgradable.

    Migration 0142 deliberately refuses to downgrade while any event carries a
    structured location snapshot or an explicit occurrence clear (the old
    schema cannot represent them; docs/architecture/location-services.md §8).
    CI runs `alembic downgrade base` on this database after the suite, so the
    synthetic places the Location Services tests create, and the synthetic
    Country or region preferences (migration 0143), are removed here at
    session end, exactly as an operator would have to before a rollback. The
    migration's guard itself is untouched and has its own coverage.
    """
    yield
    from sqlalchemy import text

    from mykhaya.db import SessionFactory

    async with SessionFactory() as db:
        await db.execute(
            text(
                "UPDATE calendar_events SET location_snapshot = NULL "
                "WHERE location_snapshot IS NOT NULL"
            )
        )
        await db.execute(
            text(
                "UPDATE calendar_event_exceptions SET location_snapshot = NULL "
                "WHERE location_snapshot IS NOT NULL"
            )
        )
        await db.execute(
            text(
                "UPDATE calendar_event_exceptions SET location_mode = 'inherit', "
                "location_text = NULL WHERE location_mode = 'clear'"
            )
        )
        # Migration 0143 likewise refuses to downgrade over saved Country or
        # region preferences without explicit authorisation (§21.15, C-2).
        await db.execute(
            text("UPDATE users SET country_code = NULL WHERE country_code IS NOT NULL")
        )
        await db.commit()


@pytest.fixture(autouse=True)
def isolated_image_storage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Root the uploaded-image storage seams in a per-test directory.

    Requests that store images (avatars, meal images, vehicle photos — and
    the showcase Demo Homes that seed all three) then never depend on the
    deployment's /data volumes existing in the test container, and never
    leave files behind between tests."""
    from mykhaya.config import get_settings

    settings = get_settings()
    for name in ("avatar_storage_dir", "meal_image_storage_dir", "vehicle_photo_storage_dir"):
        monkeypatch.setattr(settings, name, str(tmp_path / name))


@pytest.fixture(autouse=True)
async def reset_rate_limits() -> AsyncIterator[None]:
    """Give every test a fresh rate-limit budget.

    mykhaya.rate_limit keys its fixed-window counters by client IP, and the ASGI
    test transport presents the same fake peer to every test, so one test's
    requests would otherwise count against every later test's budget (e.g. the
    20-per-hour household invitation limit, long since exhausted by the time the
    last invitation test runs). The production limits themselves are untouched,
    and a test that exercises a limit still sees it enforced within the test.
    """
    from redis.asyncio import Redis
    from redis.exceptions import RedisError

    from mykhaya.config import get_settings

    redis = Redis.from_url(get_settings().redis_url, socket_timeout=2, decode_responses=True)
    try:
        keys = [key async for key in redis.scan_iter("rate:*")]
        if keys:
            await redis.delete(*keys)
    except (RedisError, OSError):
        # No Redis (e.g. a static-only local run): nothing to reset, and any test
        # that really needs the limiter fails on its own connection anyway.
        pass
    finally:
        await redis.aclose()
    yield
