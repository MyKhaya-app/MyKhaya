"""The deployment-controlled private service network allowlist (decision
D-13): parsing, fail-closed handling and destination checks. No network
traffic: resolution is patched."""

from __future__ import annotations

import socket
from typing import Any

import pytest

from mykhaya import private_networks
from mykhaya.private_networks import PrivateDestinationNotAllowedError, parse_policy


@pytest.mark.parametrize(
    ("raw", "status", "networks"),
    [
        (None, "missing", []),
        ("", "missing", []),
        ("   ", "missing", []),
        ("[]", "missing", []),
        ('["10.255.0.0/24"]', "configured", ["10.255.0.0/24"]),
        ("10.255.0.0/24, 192.168.50.0/24", "configured", ["10.255.0.0/24", "192.168.50.0/24"]),
        ('["10.255.0.9"]', "configured", ["10.255.0.9/32"]),
        ('["fd00::/64"]', "configured", ["fd00::/64"]),
        ('["100.64.0.0/10"]', "configured", ["100.64.0.0/10"]),
        # One bad entry invalidates the whole list: nothing is allowed.
        ('["10.255.0.0/24", "8.8.8.0/24"]', "invalid", []),
        ('["0.0.0.0/0"]', "invalid", []),
        ('["10.0.0.0/7"]', "invalid", []),
        ('["127.0.0.0/8"]', "invalid", []),
        ('["169.254.0.0/16"]', "invalid", []),
        ('["not-a-network"]', "invalid", []),
        ('["10.255.0.0/24", ""]', "invalid", []),
        ("[10.255.0.0/24", "invalid", []),
        ('{"networks": ["10.0.0.0/8"]}', "invalid", []),
        ("[1]", "invalid", []),
    ],
)
def test_allowlist_parsing_fails_closed(raw: str | None, status: str, networks: list[str]) -> None:
    policy = parse_policy(raw)
    assert policy.status == status
    assert [str(network) for network in policy.networks] == networks
    if status != "configured":
        assert not policy.allows(private_networks.literal_address("10.255.0.9"))  # type: ignore[arg-type]


def _fake_resolver(monkeypatch: pytest.MonkeyPatch, addresses: list[str]) -> list[str]:
    calls: list[str] = []

    async def getaddrinfo(self: Any, host: str, port: int, **_: Any) -> list[Any]:
        calls.append(host)
        return [
            (socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 0, "", (a, port))
            for a in addresses
        ]

    import asyncio

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)
    return calls


@pytest.mark.asyncio
async def test_literal_destinations_are_checked_without_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _fake_resolver(monkeypatch, [])
    policy = parse_policy('["10.255.0.0/24"]')
    assert await private_networks.checked_address("10.255.0.6", 514, policy) == "10.255.0.6"
    with pytest.raises(PrivateDestinationNotAllowedError):
        await private_networks.checked_address("10.9.0.6", 514, policy)
    assert calls == []


@pytest.mark.asyncio
async def test_hostnames_must_resolve_entirely_inside_the_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = parse_policy('["10.255.0.0/24"]')
    _fake_resolver(monkeypatch, ["10.255.0.6"])
    assert await private_networks.checked_address("graylog.example", 6514, policy) == "10.255.0.6"
    _fake_resolver(monkeypatch, ["10.255.0.6", "203.0.113.5"])
    with pytest.raises(PrivateDestinationNotAllowedError):
        await private_networks.checked_address("graylog.example", 6514, policy)
    _fake_resolver(monkeypatch, [])
    with pytest.raises(PrivateDestinationNotAllowedError):
        await private_networks.checked_address("graylog.example", 6514, policy)


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", [None, '["8.8.8.0/24"]'])
async def test_unusable_allowlists_never_allow_a_destination(raw: str | None) -> None:
    with pytest.raises(PrivateDestinationNotAllowedError):
        await private_networks.checked_address("10.255.0.6", 514, parse_policy(raw))


def test_public_view_lists_status_and_networks_only() -> None:
    assert parse_policy('["10.255.0.0/24"]').public() == {
        "status": "configured",
        "networks": ["10.255.0.0/24"],
    }
    assert parse_policy("garbage").public() == {"status": "invalid", "networks": []}
