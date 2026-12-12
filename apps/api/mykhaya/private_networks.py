"""Deployment-controlled boundary for private infrastructure integrations
(decision D-13, docs/architecture/location-services.md §5.3).

``MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS`` lists the private networks that
PCC-managed service destinations (today: Location Services' Photon and
central syslog/Graylog) may point at. Individual destinations stay managed in
PCC; this list only bounds where they may go, so a PCC session can never
redirect a private integration at MyKhaya's own containers or an arbitrary
host. It is environment-local (DEV and PROD each set their own) and never
editable in PCC.

The value is a JSON list (or comma-separated list) of CIDR networks. Every
entry must itself be a private range; one bad entry makes the whole list
``invalid``, which fails closed (nothing is allowed). An unset or empty value
is ``missing``; each integration decides what that means for it (Photon:
disabled; syslog: its pre-existing unrestricted behaviour, flagged in PCC, so
upgrading never breaks working Graylog forwarding).
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
from dataclasses import dataclass
from typing import Literal

from mykhaya.config import Settings

PolicyStatus = Literal["missing", "invalid", "configured"]
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

PRIVATE_RANGES: tuple[IPNetwork, ...] = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fc00::/7"),
)


class PrivateDestinationNotAllowedError(Exception):
    """The destination is outside the private service network allowlist (or
    the allowlist is invalid). Safe to name in diagnostics; never carries the
    destination itself."""


@dataclass(frozen=True)
class PrivateNetworkPolicy:
    status: PolicyStatus
    networks: tuple[IPNetwork, ...] = ()

    def allows(self, address: IPAddress) -> bool:
        return self.status == "configured" and any(address in net for net in self.networks)

    def public(self) -> dict[str, object]:
        """For PCC: the status and the configured networks (deployment
        metadata, already known to every operator who can read it)."""
        return {"status": self.status, "networks": [str(net) for net in self.networks]}


def is_private(address: IPAddress) -> bool:
    return any(address in network for network in PRIVATE_RANGES)


def _is_private_network(network: IPNetwork) -> bool:
    return any(network.subnet_of(rng) for rng in PRIVATE_RANGES if rng.version == network.version)  # type: ignore[arg-type]


def parse_policy(raw: str | None) -> PrivateNetworkPolicy:
    text = (raw or "").strip()
    if not text:
        return PrivateNetworkPolicy("missing")
    entries: list[object]
    if text.startswith("["):
        try:
            loaded = json.loads(text)
        except ValueError:
            return PrivateNetworkPolicy("invalid")
        if not isinstance(loaded, list):
            return PrivateNetworkPolicy("invalid")
        entries = loaded
    else:
        entries = [part.strip() for part in text.split(",")]
    networks: list[IPNetwork] = []
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip():
            return PrivateNetworkPolicy("invalid")
        try:
            network = ipaddress.ip_network(entry.strip(), strict=False)
        except ValueError:
            return PrivateNetworkPolicy("invalid")
        if not _is_private_network(network):
            return PrivateNetworkPolicy("invalid")
        networks.append(network)
    if not networks:
        return PrivateNetworkPolicy("missing")
    return PrivateNetworkPolicy("configured", tuple(networks))


def policy(settings: Settings) -> PrivateNetworkPolicy:
    return parse_policy(settings.private_service_allowed_networks)


def literal_address(host: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


async def checked_address(
    host: str, port: int, network_policy: PrivateNetworkPolicy, *, udp: bool = False
) -> str:
    """The address to connect to for ``host`` under a *configured* policy.

    A hostname is resolved once and every address it resolves to must be
    allowed (a name that resolves partly outside the allowlist is refused).
    The caller then connects to the returned address, so the name cannot be
    re-resolved somewhere else between the check and the connection."""
    if network_policy.status != "configured":
        raise PrivateDestinationNotAllowedError("private service network allowlist not usable")
    literal = literal_address(host)
    if literal is not None:
        if not network_policy.allows(literal):
            raise PrivateDestinationNotAllowedError("destination outside the allowlist")
        return str(literal)
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_DGRAM if udp else socket.SOCK_STREAM
    )
    addresses = []
    for info in infos:
        resolved = literal_address(str(info[4][0]).split("%")[0])
        if resolved is None or not network_policy.allows(resolved):
            raise PrivateDestinationNotAllowedError("destination outside the allowlist")
        addresses.append(str(resolved))
    if not addresses:
        raise PrivateDestinationNotAllowedError("destination did not resolve")
    return addresses[0]
