"""Personal app themes (Phase 4): authoritative availability reasons and the
Platform Control Centre Themes management API (/platform/themes).

See docs/architecture/app-themes.md ("Platform Control Centre: Themes").
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update
from test_app_themes import (
    CHRISTMAS,
    CHRISTMAS_WINDOW,
    LONDON,
    LOS_ANGELES,
    ON,
    _get,
    _owner,
    _put,
    _set_platform,
    at,
)
from test_app_themes import client as client  # noqa: F401
from test_platform_subscriptions import admin_factory as admin_factory  # noqa: F401
from test_platform_subscriptions import admin_login
from test_platform_subscriptions import unsafe as admin_unsafe

from mykhaya import themes
from mykhaya.db import SessionFactory
from mykhaya.main import app
from mykhaya.models import (
    AdministrativeAuditEvent,
    PlatformAdministrator,
    PlatformRole,
    PlatformSession,
    PlatformTheme,
    PlatformThemeWindow,
    SubscriptionPlan,
    UserThemePreference,
)
from mykhaya.theme_admin import (
    ThemeAdminError,
    check_window,
    removes_availability,
    set_theme_enabled,
    windows_overlap,
)
from mykhaya.themes import (
    AvailabilityReason,
    AvailabilityWindow,
    EntitlementContext,
    PreferenceState,
    ThemeKey,
    ThemeState,
    WindowKind,
    availability_reason,
    evaluate,
    next_available_from,
)

ADMIN_ORIGIN = "http://admin.localhost:8080"
BASE = "/api/v1/platform/themes"
REASON = "Seasonal schedule maintenance for testing"
HOME = uuid.UUID("00000000-0000-7000-8000-0000000000b2")
PAID = EntitlementContext(home_id=HOME, entitled=True)
AUCKLAND = ZoneInfo("Pacific/Auckland")

AdminFactory = Callable[[PlatformRole], Awaitable[PlatformAdministrator]]


def one_off(start: date, end: date) -> AvailabilityWindow:
    return AvailabilityWindow(WindowKind.one_off, start_date=start, end_date=end)


def annual(sm: int, sd: int, em: int, ed: int) -> AvailabilityWindow:
    return AvailabilityWindow(
        WindowKind.annual, start_month=sm, start_day=sd, end_month=em, end_day=ed
    )


def single(day: date) -> AvailabilityWindow:
    return AvailabilityWindow(WindowKind.single_day, start_date=day)


# --- Authoritative availability reasons (Phase 3 review 2.2) -----------------------


def test_reason_precedence_and_next_window() -> None:
    july = date(2026, 7, 14)
    on = ON[ThemeKey.christmas]
    # Out of season with the annual window: scheduled for 1 December.
    assert availability_reason(ThemeKey.christmas, on, july, entitled=True) == (
        AvailabilityReason.scheduled,
        date(2026, 12, 1),
    )
    # In season: available.
    assert availability_reason(ThemeKey.christmas, on, date(2026, 12, 24), entitled=True) == (
        AvailabilityReason.available,
        None,
    )
    # Not entitled wins, but the next date is still known.
    assert availability_reason(ThemeKey.christmas, on, july, entitled=False) == (
        AvailabilityReason.subscription_restricted,
        date(2026, 12, 1),
    )
    # The per-theme switch off: no next date is promised.
    off = ThemeState(enabled=False, windows=(CHRISTMAS_WINDOW,))
    assert availability_reason(ThemeKey.christmas, off, july, entitled=True) == (
        AvailabilityReason.theme_disabled,
        None,
    )
    assert availability_reason(ThemeKey.christmas, None, july, entitled=True)[0] == (
        AvailabilityReason.theme_disabled
    )
    # Enabled but nothing scheduled.
    bare = ThemeState(enabled=True)
    assert availability_reason(ThemeKey.christmas, bare, date(2026, 12, 5), entitled=True) == (
        AvailabilityReason.outside_window,
        None,
    )
    # Classic is always available, entitled or not.
    assert availability_reason(ThemeKey.classic, None, july, entitled=False) == (
        AvailabilityReason.available,
        None,
    )


def test_next_window_within_the_season_and_after_it_ends() -> None:
    state = ThemeState(enabled=True, windows=(one_off(date(2026, 12, 20), date(2026, 12, 27)),))
    assert next_available_from(ThemeKey.christmas, state, date(2026, 12, 5)) == date(2026, 12, 20)
    assert availability_reason(ThemeKey.christmas, state, date(2026, 12, 5), True)[0] == (
        AvailabilityReason.scheduled
    )
    # After a one-off has ended there is nothing further.
    assert availability_reason(ThemeKey.christmas, state, date(2026, 12, 28), True) == (
        AvailabilityReason.outside_window,
        None,
    )
    # A single day is offered on that day only.
    day = ThemeState(enabled=True, windows=(single(date(2026, 12, 25)),))
    assert next_available_from(ThemeKey.christmas, day, date(2026, 12, 24)) == date(2026, 12, 25)
    assert availability_reason(ThemeKey.christmas, day, date(2026, 12, 25), True)[0] == (
        AvailabilityReason.available
    )


def test_reason_uses_the_effective_timezone() -> None:
    # 30 Nov 12:00 UTC is already 1 December in Auckland, not in Los Angeles.
    now = datetime(2026, 11, 30, 12, tzinfo=UTC)
    nz = evaluate(PreferenceState(), ON, now, AUCKLAND, PAID)
    la = evaluate(PreferenceState(), ON, now, LOS_ANGELES, PAID)
    christmas_nz = next(t for t in nz.themes if t.key == ThemeKey.christmas)
    christmas_la = next(t for t in la.themes if t.key == ThemeKey.christmas)
    assert christmas_nz.availability_reason == AvailabilityReason.available
    assert christmas_la.availability_reason == AvailabilityReason.scheduled
    assert christmas_la.available_from == date(2026, 12, 1)


# --- Schedule rules ------------------------------------------------------------------


def test_overlap_detection_is_deterministic_and_ends_are_exclusive() -> None:
    key = ThemeKey.christmas
    assert windows_overlap(key, annual(12, 1, 12, 10), annual(12, 5, 12, 20))
    assert not windows_overlap(key, annual(12, 1, 12, 10), annual(12, 10, 12, 20))
    assert windows_overlap(key, CHRISTMAS_WINDOW, single(date(2026, 12, 25)))
    assert not windows_overlap(
        key, annual(12, 1, 12, 10), one_off(date(2026, 12, 10), date(2026, 12, 12))
    )
    assert windows_overlap(
        key, one_off(date(2026, 12, 1), date(2026, 12, 5)), single(date(2026, 12, 4))
    )
    # Different seasons never overlap.
    assert not windows_overlap(
        key, one_off(date(2026, 12, 1), date(2026, 12, 5)), single(date(2027, 12, 4))
    )


def test_check_window_rules() -> None:
    key = ThemeKey.christmas
    today = date(2026, 12, 2)
    existing = [(uuid.uuid4(), annual(12, 1, 12, 10))]
    check_window(key, annual(12, 10, 1, 1), existing, today)  # adjacent is fine
    with pytest.raises(ThemeAdminError) as duplicate:
        check_window(key, annual(12, 1, 12, 10), existing, today)
    assert duplicate.value.status == 409
    with pytest.raises(ThemeAdminError) as overlap:
        check_window(key, single(date(2026, 12, 9)), existing, today)
    assert overlap.value.status == 409
    for bad in (
        AvailabilityWindow(WindowKind.permanent),
        annual(11, 20, 12, 5),
        one_off(date(2026, 12, 20), date(2027, 1, 3)),
        single(date(2027, 3, 1)),
    ):
        with pytest.raises(ThemeAdminError) as invalid:
            check_window(key, bad, [], today)
        assert invalid.value.status == 422
    with pytest.raises(ThemeAdminError) as ended:
        check_window(key, single(date(2026, 12, 1)), [], today)
    assert ended.value.status == 422


def test_only_removed_availability_counts_as_a_reduction() -> None:
    key = ThemeKey.christmas
    full = ThemeState(enabled=True, windows=(CHRISTMAS_WINDOW,))
    shorter = ThemeState(enabled=True, windows=(annual(12, 1, 12, 20),))
    extra = ThemeState(enabled=True, windows=(annual(12, 1, 12, 20), single(date(2026, 12, 22))))
    today = date(2026, 12, 10)
    assert removes_availability(key, full, shorter, today)
    assert not removes_availability(key, shorter, full, today)
    assert not removes_availability(key, shorter, extra, today)
    # Removing only days that have already passed is not a reduction.
    past = ThemeState(enabled=True, windows=(one_off(date(2026, 12, 1), date(2026, 12, 5)),))
    assert not removes_availability(key, past, ThemeState(enabled=True), today)


# --- PCC API -----------------------------------------------------------------------


@pytest.fixture
async def admin() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("172.16.0.2", 44100)),
        base_url=ADMIN_ORIGIN,
        headers={"Origin": ADMIN_ORIGIN, "X-Forwarded-For": "127.0.0.1"},
    ) as value:
        yield value


async def _restore_christmas() -> None:
    async with SessionFactory() as db:
        await db.execute(
            delete(PlatformThemeWindow).where(PlatformThemeWindow.theme_key == "christmas")
        )
        await db.execute(
            update(PlatformTheme)
            .where(PlatformTheme.theme_key == "christmas")
            .values(enabled=False, selections_reset_at=None, updated_by=None)
        )
        db.add(
            PlatformThemeWindow(
                theme_key="christmas",
                kind="annual",
                start_month=12,
                start_day=1,
                end_month=1,
                end_day=1,
            )
        )
        await db.commit()


@pytest.fixture
async def pinned(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Theme clock pinned to 10 December 2026 09:00 London (consumer and PCC),
    the platform feature on and Christmas disabled with its seeded window.
    Restores the seeded state afterwards."""
    monkeypatch.setattr(themes, "utc_now", lambda: at(LONDON, 2026, 12, 10, 9))
    await _restore_christmas()
    await _set_platform(feature=True, christmas=False)
    yield
    await _restore_christmas()
    await _set_platform(feature=False, christmas=False)


async def _audits(admin_id: uuid.UUID) -> list[AdministrativeAuditEvent]:
    async with SessionFactory() as db:
        return list(
            (
                await db.scalars(
                    select(AdministrativeAuditEvent)
                    .where(
                        AdministrativeAuditEvent.administrator_id == admin_id,
                        AdministrativeAuditEvent.action.like("app_theme.%"),
                    )
                    .order_by(AdministrativeAuditEvent.created_at)
                )
            ).all()
        )


async def _christmas_row() -> PlatformTheme:
    async with SessionFactory() as db:
        row = await db.scalar(select(PlatformTheme).where(PlatformTheme.theme_key == "christmas"))
        assert row is not None
        return row


async def _signed_in_operator(
    admin: AsyncClient, factory: AdminFactory, role: PlatformRole = PlatformRole.owner
) -> PlatformAdministrator:
    operator = await factory(role)
    await admin_login(admin, operator)
    return operator


def _body(**values: object) -> dict[str, object]:
    return {"reason": REASON, "confirmed": True, **values}


@pytest.mark.asyncio
async def test_listing_reports_registry_configuration_and_global_flag(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    pinned: None,
) -> None:
    await _signed_in_operator(admin, admin_factory)
    response = await admin.get(BASE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["can_manage"] is True
    assert body["reference_timezone"] == "Europe/London"
    assert body["reference_date"] == "2026-12-10"
    assert body["max_propagation_minutes"] == 15
    assert body["feature"] == {"key": "app_themes", "enabled": True, "release_state": "internal"}
    keys = [theme["key"] for theme in body["themes"]]
    assert keys == ["classic", "christmas"]
    classic, christmas = body["themes"]
    assert classic["protected"] is True and classic["enabled"] is True
    assert classic["window_kinds"] == [] and classic["entitlement"] is None
    assert christmas["protected"] is False and christmas["enabled"] is False
    assert christmas["category"] == "seasonal"
    assert christmas["version"] == 1
    assert christmas["window_kinds"] == ["annual", "single_day", "one_off"]
    assert christmas["permitted"] == {
        "start_month": 12,
        "start_day": 1,
        "end_month": 1,
        "end_day": 1,
    }
    assert christmas["availability"]["reason"] == "theme_disabled"
    assert christmas["activation_policy"] == "explicit_selection"
    plans = {item["plan"]: item["included"] for item in christmas["entitlement"]["plans"]}
    assert plans == {"free": False, "family": True, "ultimate": True}
    [window] = christmas["windows"]
    assert window["kind"] == "annual" and window["valid"] is True and window["current"] is False
    # 10 December is inside the window, but the theme is disabled: covers
    # today without being current.
    assert window["covers_today"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "role",
    [PlatformRole.readonly, PlatformRole.support, PlatformRole.security],
)
async def test_non_operators_can_read_but_never_change(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    pinned: None,
    role: PlatformRole,
) -> None:
    operator = await _signed_in_operator(admin, admin_factory, role)
    listing = await admin.get(BASE)
    assert listing.status_code == 200 and listing.json()["can_manage"] is False
    window_id = listing.json()["themes"][1]["windows"][0]["id"]
    attempts = [
        ("PUT", f"{BASE}/christmas", _body(enabled=True)),
        ("POST", f"{BASE}/christmas/windows", _body(kind="single_day", start_date="2026-12-24")),
        (
            "PUT",
            f"{BASE}/christmas/windows/{window_id}",
            _body(kind="annual", start_month=12, start_day=1, end_month=12, end_day=26),
        ),
        ("DELETE", f"{BASE}/christmas/windows/{window_id}", _body()),
    ]
    for method, path, payload in attempts:
        response = await admin_unsafe(admin, method, path, json=payload)
        assert response.status_code == 403, (method, path, response.text)
    assert (await _christmas_row()).enabled is False
    assert await _audits(operator.id) == []


@pytest.mark.asyncio
async def test_anonymous_and_csrf_less_requests_are_refused(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    pinned: None,
) -> None:
    assert (await admin.get(BASE)).status_code == 401
    await _signed_in_operator(admin, admin_factory)
    no_csrf = await admin.put(f"{BASE}/christmas", json=_body(enabled=True))
    assert no_csrf.status_code == 403
    assert (await _christmas_row()).enabled is False


@pytest.mark.asyncio
async def test_changes_need_recent_auth_a_reason_and_confirmation(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    pinned: None,
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    short = await admin_unsafe(
        admin, "PUT", f"{BASE}/christmas", json={"enabled": True, "reason": "x", "confirmed": True}
    )
    assert short.status_code == 422
    unconfirmed = await admin_unsafe(
        admin, "PUT", f"{BASE}/christmas", json={"enabled": True, "reason": REASON}
    )
    assert unconfirmed.status_code == 422
    async with SessionFactory() as db:
        await db.execute(
            update(PlatformSession)
            .where(PlatformSession.administrator_id == operator.id)
            .values(authenticated_at=datetime.now(UTC) - timedelta(hours=2))
        )
        await db.commit()
    stale = await admin_unsafe(admin, "PUT", f"{BASE}/christmas", json=_body(enabled=True))
    assert stale.status_code == 403
    assert "Recent administrator authentication" in stale.text
    assert (await _christmas_row()).enabled is False
    assert await _audits(operator.id) == []


@pytest.mark.asyncio
async def test_classic_is_protected_and_unknown_themes_do_not_exist(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    pinned: None,
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    for method, path, payload in (
        ("PUT", f"{BASE}/classic", _body(enabled=False)),
        ("POST", f"{BASE}/classic/windows", _body(kind="single_day", start_date="2026-12-24")),
        ("DELETE", f"{BASE}/classic/windows/{uuid.uuid4()}", _body()),
    ):
        response = await admin_unsafe(admin, method, path, json=payload)
        assert response.status_code == 409, response.text
        assert "permanent" in response.json()["detail"]
    unknown = await admin_unsafe(admin, "PUT", f"{BASE}/halloween", json=_body(enabled=True))
    assert unknown.status_code == 404
    # No field accepts CSS, HTML, scripts, URLs or artwork.
    smuggled = await admin_unsafe(
        admin, "PUT", f"{BASE}/christmas", json=_body(enabled=True, css="body{}")
    )
    assert smuggled.status_code == 422
    assert await _audits(operator.id) == []


@pytest.mark.asyncio
async def test_disable_resets_selections_atomically_and_reenable_never_revives(
    client: AsyncClient,  # noqa: F811
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    pinned: None,
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    enabled = await admin_unsafe(admin, "PUT", f"{BASE}/christmas", json=_body(enabled=True))
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["availability"]["reason"] == "available"
    assert (await _christmas_row()).selections_reset_at is None

    user_id, home = await _owner(client, "themes-pcc-kill")
    assert (await _put(client, home, CHRISTMAS)).json()["effective_theme"] == "christmas"

    # A no-op is refused and resets nothing.
    noop = await admin_unsafe(admin, "PUT", f"{BASE}/christmas", json=_body(enabled=True))
    assert noop.status_code == 409
    assert (await _christmas_row()).selections_reset_at is None

    disabled = await admin_unsafe(admin, "PUT", f"{BASE}/christmas", json=_body(enabled=False))
    assert disabled.status_code == 200, disabled.text
    row = await _christmas_row()
    assert row.enabled is False and row.selections_reset_at is not None
    async with SessionFactory() as db:
        preference = await db.scalar(
            select(UserThemePreference).where(UserThemePreference.user_id == user_id)
        )
        assert preference is not None and preference.selected_at is not None
        # The boundary covers the selection whatever the clocks say.
        assert row.selections_reset_at >= preference.selected_at
    reset_at = row.selections_reset_at
    appearance = await _get(client, home)
    assert appearance["effective_theme"] == "classic"
    option = next(t for t in appearance["themes"] if t["key"] == "christmas")
    assert option["availability_reason"] == "theme_disabled"

    again = await admin_unsafe(admin, "PUT", f"{BASE}/christmas", json=_body(enabled=True))
    assert again.status_code == 200
    assert (await _christmas_row()).selections_reset_at == reset_at  # never reversed
    assert (await _get(client, home))["effective_theme"] == "classic"  # not revived
    # A fresh, explicit choice works again, even with this process's clock
    # behind the recorded boundary.
    assert (await _put(client, home, CHRISTMAS)).json()["effective_theme"] == "christmas"

    audits = await _audits(operator.id)
    assert [event.action for event in audits] == [
        "app_theme.enabled",
        "app_theme.disabled",
        "app_theme.enabled",
    ]
    disable = audits[1]
    assert disable.outcome == "succeeded"
    assert disable.reason == REASON
    assert disable.target_type == "app_theme"
    assert disable.previous_values["enabled"] is True
    assert disable.new_values["enabled"] is False
    assert disable.new_values["selections_reset"] is True
    assert audits[2].new_values["selections_reset"] is False


@pytest.mark.asyncio
async def test_window_lifecycle_validation_and_audit(
    client: AsyncClient,  # noqa: F811
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    pinned: None,
) -> None:
    operator = await _signed_in_operator(admin, admin_factory)
    await admin_unsafe(admin, "PUT", f"{BASE}/christmas", json=_body(enabled=True))
    listing = (await admin.get(BASE)).json()
    seeded = listing["themes"][1]["windows"][0]
    assert seeded["current"] is True

    # Validation failures change nothing and are not audited.
    for payload, expected in (
        (_body(kind="permanent"), 422),
        (_body(kind="single_day", start_date="2026-12-24"), 409),  # overlaps the annual window
        (_body(kind="annual", start_month=12, start_day=1, end_month=1, end_day=1), 409),
        (_body(kind="one_off", start_date="2026-12-20", end_date="2027-01-02"), 422),
        (_body(kind="single_day", start_date="2026-12-05"), 422),  # already ended
        (_body(kind="annual", start_month=2, start_day=29, end_month=3, end_day=1), 422),
    ):
        response = await admin_unsafe(admin, "POST", f"{BASE}/christmas/windows", json=payload)
        assert response.status_code == expected, (payload, response.text)
    assert [a.action for a in await _audits(operator.id)] == ["app_theme.enabled"]

    _, home = await _owner(client, "themes-pcc-window")
    assert (await _put(client, home, CHRISTMAS)).json()["effective_theme"] == "christmas"

    # Shortening the annual window to end on 20 December removes future
    # days, so existing selections are reset.
    shortened = await admin_unsafe(
        admin,
        "PUT",
        f"{BASE}/christmas/windows/{seeded['id']}",
        json=_body(kind="annual", start_month=12, start_day=1, end_month=12, end_day=20),
    )
    assert shortened.status_code == 200, shortened.text
    assert (await _christmas_row()).selections_reset_at is not None
    assert (await _get(client, home))["effective_theme"] == "classic"
    reset_at = (await _christmas_row()).selections_reset_at

    # Adding a day never resets.
    added = await admin_unsafe(
        admin,
        "POST",
        f"{BASE}/christmas/windows",
        json=_body(kind="single_day", start_date="2026-12-24"),
    )
    assert added.status_code == 201, added.text
    assert (await _christmas_row()).selections_reset_at == reset_at
    created_id = next(w["id"] for w in added.json()["windows"] if w["kind"] == "single_day")

    # Unchanged edits are refused.
    same = await admin_unsafe(
        admin,
        "PUT",
        f"{BASE}/christmas/windows/{created_id}",
        json=_body(kind="single_day", start_date="2026-12-24"),
    )
    assert same.status_code == 409

    # Deleting a future day resets again (it removes availability).
    deleted = await admin_unsafe(
        admin, "DELETE", f"{BASE}/christmas/windows/{created_id}", json=_body()
    )
    assert deleted.status_code == 200, deleted.text
    assert (await _christmas_row()).selections_reset_at >= reset_at
    missing = await admin_unsafe(
        admin, "DELETE", f"{BASE}/christmas/windows/{created_id}", json=_body()
    )
    assert missing.status_code == 404

    audits = await _audits(operator.id)
    assert [a.action for a in audits] == [
        "app_theme.enabled",
        "app_theme.window_updated",
        "app_theme.window_created",
        "app_theme.window_deleted",
    ]
    updated, created, removed = audits[1:]
    assert updated.target_type == "app_theme_window"
    assert updated.previous_values["end_month"] == 1
    assert updated.new_values["end_day"] == 20
    assert updated.new_values["selections_reset"] is True
    assert created.new_values["selections_reset"] is False
    assert created.previous_values is None or created.previous_values == {}
    assert removed.new_values["deleted"] is True
    assert removed.previous_values["start_date"] == "2026-12-24"


@pytest.mark.asyncio
async def test_window_limit_is_enforced(
    admin: AsyncClient,
    admin_factory: AdminFactory,  # noqa: F811
    pinned: None,
) -> None:
    await _signed_in_operator(admin, admin_factory)
    async with SessionFactory() as db:
        await db.execute(
            delete(PlatformThemeWindow).where(PlatformThemeWindow.theme_key == "christmas")
        )
        for day in range(12, 24):
            db.add(
                PlatformThemeWindow(
                    theme_key="christmas", kind="single_day", start_date=date(2026, 12, day)
                )
            )
        await db.commit()
    response = await admin_unsafe(
        admin,
        "POST",
        f"{BASE}/christmas/windows",
        json=_body(kind="single_day", start_date="2026-12-28"),
    )
    assert response.status_code == 409
    assert "at most 12" in response.text


@pytest.mark.asyncio
async def test_a_selection_and_a_disable_never_interleave(
    client: AsyncClient,  # noqa: F811
    pinned: None,
) -> None:
    """A selection in flight holds the theme row share lock: the disable
    waits for it, and its reset boundary then covers that selection."""
    user, _ = await _owner(client, "themes-pcc-lock")
    async with SessionFactory() as db:
        await db.execute(
            update(PlatformTheme).where(PlatformTheme.theme_key == "christmas").values(enabled=True)
        )
        await db.commit()
    selected_at = at(LONDON, 2026, 12, 31, 23)  # deliberately later than "now"
    selection = SessionFactory()
    disable = SessionFactory()
    try:
        await selection.execute(select(PlatformTheme.id).with_for_update(read=True))
        selection.add(
            UserThemePreference(
                user_id=user,
                seasonal_themes_enabled=True,
                selected_theme="christmas",
                selected_at=selected_at,
                selection_starts_on=date(2026, 12, 1),
                selection_ends_on=date(2027, 1, 1),
            )
        )
        await selection.flush()
        task = asyncio.create_task(
            set_theme_enabled(disable, ThemeKey.christmas, False, None, themes.utc_now())  # type: ignore[arg-type]
        )
        await asyncio.sleep(0.3)
        assert not task.done()  # blocked behind the in-flight selection
        await selection.commit()
        change = await asyncio.wait_for(task, timeout=10)
        await disable.commit()
        assert change.reset_at is not None and change.reset_at >= selected_at
    finally:
        await selection.close()
        await disable.close()


@pytest.mark.asyncio
async def test_consumer_reasons_over_http(
    client: AsyncClient,  # noqa: F811
    pinned: None,
) -> None:
    _, free_home = await _owner(client, "themes-pcc-free", plan=SubscriptionPlan.free)
    free = await _get(client, free_home)
    option = next(t for t in free["themes"] if t["key"] == "christmas")
    assert option["availability_reason"] == "subscription_restricted"
    classic = next(t for t in free["themes"] if t["key"] == "classic")
    assert classic["availability_reason"] == "available"
    assert classic["available_from"] is None
