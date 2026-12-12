"""Central syslog under the private service network allowlist (decision D-13).

The Graylog destination stays PCC-managed with its own protocol, port and TLS
settings; the deployment allowlist only bounds where it may point. A missing
allowlist keeps the pre-existing behaviour exactly (no regression on
upgrade); an invalid one fails closed; a configured one is enforced at save
time and again at send time, connecting to the checked address. No network
traffic: connections and resolution are patched."""

from __future__ import annotations

import asyncio
import socket
import ssl
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from test_platform_subscriptions import ADMIN_ORIGIN, admin_login
from test_platform_subscriptions import admin_factory as admin_factory  # noqa: F401
from test_platform_subscriptions import unsafe as admin_unsafe

from mykhaya.config import Settings, get_settings
from mykhaya.db import SessionFactory
from mykhaya.main import app
from mykhaya.models import (
    AdministrativeAuditEvent,
    PlatformAdministrator,
    PlatformRole,
    PlatformSetting,
)
from mykhaya.private_networks import PrivateDestinationNotAllowedError, parse_policy
from mykhaya.syslog_forwarding import (
    SyslogConfig,
    SyslogDispatcher,
    destination_problem,
    send_syslog,
)

AdminFactory = Callable[[PlatformRole], Awaitable[PlatformAdministrator]]
ALLOWED = '["10.255.0.0/24"]'
REASON = "Point central logging at the private Graylog server."


def config(**overrides: object) -> SyslogConfig:
    value = {"enabled": True, "host": "10.255.0.6", "port": 6514, **overrides}
    return SyslogConfig.from_value(value, "test")


class _Writer:
    def __init__(self) -> None:
        self.payload = b""

    def write(self, payload: bytes) -> None:
        self.payload = payload

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        return None

    async def wait_closed(self) -> None:
        return None


def _capture_connections(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    async def open_connection(host: str, port: int, **kwargs: Any) -> tuple[None, _Writer]:
        seen.append({"host": host, "port": port, **kwargs})
        return None, _Writer()

    monkeypatch.setattr("mykhaya.syslog_forwarding.asyncio.open_connection", open_connection)
    return seen


def _resolve_to(monkeypatch: pytest.MonkeyPatch, addresses: list[str]) -> None:
    async def getaddrinfo(self: Any, host: str, port: int, **_: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (a, port)) for a in addresses]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)


@pytest.mark.asyncio
async def test_missing_allowlist_keeps_the_existing_transport_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _capture_connections(monkeypatch)
    await send_syslog(config(host="graylog.internal", protocol="tls"), b"payload")
    await send_syslog(
        config(host="graylog.internal", protocol="tcp"),
        b"payload",
        network_policy=parse_policy(None),
    )
    assert [c["host"] for c in seen] == ["graylog.internal", "graylog.internal"]
    assert seen[0]["server_hostname"] == "graylog.internal"


@pytest.mark.asyncio
async def test_configured_allowlist_connects_to_the_checked_address_keeping_tls_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _capture_connections(monkeypatch)
    _resolve_to(monkeypatch, ["10.255.0.6"])
    await send_syslog(
        config(host="graylog.internal", protocol="tls"),
        b"payload",
        network_policy=parse_policy(ALLOWED),
    )
    assert seen[0]["host"] == "10.255.0.6"
    assert seen[0]["port"] == 6514
    # Certificate verification still uses the configured name.
    assert seen[0]["server_hostname"] == "graylog.internal"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("host", "resolved", "allowlist"),
    [
        ("10.9.0.6", [], ALLOWED),
        ("graylog.internal", ["203.0.113.5"], ALLOWED),
        ("graylog.internal", ["10.255.0.6", "203.0.113.5"], ALLOWED),
        ("10.255.0.6", [], '["not-a-network"]'),
    ],
)
async def test_destinations_outside_a_set_allowlist_are_never_contacted(
    monkeypatch: pytest.MonkeyPatch, host: str, resolved: list[str], allowlist: str
) -> None:
    seen = _capture_connections(monkeypatch)
    _resolve_to(monkeypatch, resolved)
    with pytest.raises(PrivateDestinationNotAllowedError):
        await send_syslog(config(host=host), b"payload", network_policy=parse_policy(allowlist))
    assert seen == []


@pytest.mark.asyncio
@pytest.mark.parametrize("allowlist", [None, ALLOWED])
async def test_tls_certificate_verification_is_unchanged_by_the_allowlist(
    monkeypatch: pytest.MonkeyPatch, allowlist: str | None
) -> None:
    """Connecting to the checked address must not weaken TLS: the default
    context still requires a valid certificate for the configured host name,
    with or without an allowlist."""
    seen = _capture_connections(monkeypatch)
    _resolve_to(monkeypatch, ["10.255.0.6"])
    await send_syslog(
        config(host="graylog.internal", protocol="tls"),
        b"payload",
        network_policy=parse_policy(allowlist),
    )
    context = seen[0]["ssl"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert seen[0]["server_hostname"] == "graylog.internal"
    assert seen[0]["host"] == ("10.255.0.6" if allowlist else "graylog.internal")


@pytest.mark.asyncio
async def test_tls_verify_off_stays_an_explicit_operator_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _capture_connections(monkeypatch)
    _resolve_to(monkeypatch, ["10.255.0.6"])
    await send_syslog(
        config(host="graylog.internal", protocol="tls", tls_verify=False),
        b"payload",
        network_policy=parse_policy(ALLOWED),
    )
    context = seen[0]["ssl"]
    assert context.verify_mode == ssl.CERT_NONE
    assert context.check_hostname is False


@pytest.mark.asyncio
async def test_plain_tcp_has_no_tls_context(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _capture_connections(monkeypatch)
    await send_syslog(config(protocol="tcp"), b"payload", network_policy=parse_policy(ALLOWED))
    assert seen[0]["ssl"] is None
    assert seen[0]["server_hostname"] is None


@pytest.mark.asyncio
async def test_unresolvable_host_under_an_allowlist_is_never_contacted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = _capture_connections(monkeypatch)

    async def unresolvable(self: Any, host: str, port: int, **_: Any) -> list[Any]:
        raise socket.gaierror("no such host")

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", unresolvable)
    with pytest.raises(OSError):
        await send_syslog(
            config(host="graylog.invalid"), b"payload", network_policy=parse_policy(ALLOWED)
        )
    assert seen == []


@pytest.mark.asyncio
async def test_udp_uses_the_checked_address(monkeypatch: pytest.MonkeyPatch) -> None:
    targets: list[Any] = []

    class Transport:
        def sendto(self, payload: bytes) -> None:
            return None

        def close(self) -> None:
            return None

    async def endpoint(*args: object, **kwargs: Any) -> tuple[Transport, None]:
        targets.append(kwargs["remote_addr"])
        return Transport(), None

    monkeypatch.setattr(asyncio.get_running_loop(), "create_datagram_endpoint", endpoint)
    _resolve_to(monkeypatch, ["10.255.0.6"])
    await send_syslog(
        config(host="graylog.internal", protocol="udp", port=514),
        b"payload",
        network_policy=parse_policy(ALLOWED),
    )
    assert targets == [("10.255.0.6", 514)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("allowlist", "forwarded"),
    [(None, True), (ALLOWED, True), ('["10.9.0.0/24"]', False), ('["junk"]', False)],
)
async def test_dispatcher_applies_the_deployment_allowlist(
    monkeypatch: pytest.MonkeyPatch, allowlist: str | None, forwarded: bool
) -> None:
    seen = _capture_connections(monkeypatch)
    settings = get_settings().model_copy(update={"private_service_allowed_networks": allowlist})
    dispatcher = SyslogDispatcher(settings, service="test")
    dispatcher.config = config()
    await dispatcher.start()
    try:
        delivered = await dispatcher.enqueue_and_wait({"event": "probe", "level": "info"})
    finally:
        await dispatcher.stop()
    assert delivered is forwarded
    assert bool(seen) is forwarded
    if not forwarded:
        assert dispatcher.last_error == "PrivateDestinationNotAllowedError"


@pytest.mark.asyncio
async def test_destination_problem_messages_name_no_destination(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert await destination_problem(config(), parse_policy(None)) is None
    assert await destination_problem(config(), parse_policy(ALLOWED)) is None
    outside = await destination_problem(config(host="10.9.0.6"), parse_policy(ALLOWED))
    assert outside is not None and "10.9" not in outside
    invalid = await destination_problem(config(), parse_policy('["junk"]'))
    assert invalid is not None and "invalid" in invalid

    async def unresolvable(self: Any, host: str, port: int, **_: Any) -> list[Any]:
        raise socket.gaierror("no such host")

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", unresolvable)
    missing = await destination_problem(config(host="graylog.invalid"), parse_policy(ALLOWED))
    assert missing == "The syslog destination host name could not be resolved."


# --- PCC Settings → Central logging ------------------------------------------


@pytest.fixture
async def stored_syslog() -> AsyncIterator[None]:
    async with SessionFactory() as db:
        row = await db.scalar(
            select(PlatformSetting).where(PlatformSetting.key == "central_syslog")
        )
        original = dict(row.value) if row else None
    yield
    async with SessionFactory() as db:
        await db.execute(delete(PlatformSetting).where(PlatformSetting.key == "central_syslog"))
        if original is not None:
            db.add(PlatformSetting(key="central_syslog", value=original))
        await db.commit()


async def _pcc(allowlist: str | None) -> AsyncIterator[AsyncClient]:
    settings: Settings = get_settings().model_copy(
        update={"private_service_allowed_networks": allowlist}
    )
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("172.16.0.2", 44100)),
            base_url=ADMIN_ORIGIN,
            headers={"Origin": ADMIN_ORIGIN, "X-Forwarded-For": "127.0.0.1"},
        ) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_settings, None)


def _syslog_body(**values: object) -> dict[str, object]:
    return {
        "reason": REASON,
        "confirmed": True,
        "enabled": True,
        "host": "10.255.0.6",
        "port": 6514,
        "protocol": "tls",
        "environment": "test",
        **values,
    }


async def _syslog_audits(owner: PlatformAdministrator) -> int:
    async with SessionFactory() as db:
        rows = await db.scalars(
            select(AdministrativeAuditEvent).where(
                AdministrativeAuditEvent.administrator_id == owner.id,
                AdministrativeAuditEvent.action == "central_logging.syslog_settings_changed",
            )
        )
        return len(list(rows.all()))


@pytest.mark.asyncio
async def test_syslog_save_without_an_allowlist_behaves_as_before(
    stored_syslog: None,
    admin_factory: AdminFactory,  # noqa: F811
) -> None:
    async for client in _pcc(None):
        owner = await admin_factory(PlatformRole.owner)
        await admin_login(client, owner)
        saved = await admin_unsafe(
            client, "PUT", "/api/v1/platform/logging/syslog", json=_syslog_body(host="8.8.8.8")
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["allowed_networks"] == {"status": "missing", "networks": []}
        view = await client.get("/api/v1/platform/logging/syslog")
        assert view.json()["host"] == "8.8.8.8"
        assert view.json()["allowed_networks"]["status"] == "missing"
        assert await _syslog_audits(owner) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("allowlist", "host", "accepted"),
    [
        (ALLOWED, "10.255.0.6", True),
        (ALLOWED, "10.9.0.6", False),
        (ALLOWED, "8.8.8.8", False),
        ('["junk"]', "10.255.0.6", False),
    ],
)
async def test_syslog_save_is_bounded_by_a_set_allowlist(
    stored_syslog: None,
    admin_factory: AdminFactory,  # noqa: F811
    allowlist: str,
    host: str,
    accepted: bool,
) -> None:
    async for client in _pcc(allowlist):
        owner = await admin_factory(PlatformRole.owner)
        await admin_login(client, owner)
        response = await admin_unsafe(
            client, "PUT", "/api/v1/platform/logging/syslog", json=_syslog_body(host=host)
        )
        assert response.status_code == (200 if accepted else 422), response.text
        assert await _syslog_audits(owner) == (1 if accepted else 0)
        # Switching forwarding off is always possible, whatever the allowlist.
        off = await admin_unsafe(
            client,
            "PUT",
            "/api/v1/platform/logging/syslog",
            json=_syslog_body(host=host, enabled=False),
        )
        assert off.status_code == 200, off.text
