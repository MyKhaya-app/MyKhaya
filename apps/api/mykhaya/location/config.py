"""Location Services configuration: the PCC ``location_services`` platform
setting (approved decisions D-5 and D-13), including the private Photon
destination, bounded by the deployment's private service network allowlist
(``MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS``, mykhaya.private_networks).

The setting is one structured, typed ``PlatformSetting`` row, read per
request and per monitoring check (API and scheduler alike), so a PCC change
applies on the next request with no restart. Every value is bounded, and every
limit is additionally capped by the deployment ceilings in ``Settings`` — PCC
can lower a limit but never raise it above the ceiling.

Geoapify is not configurable in Release B: it stays locked until the agreed
compliance approvals exist and the Release C adapter ships (decision D-9);
its credential stays deployment-managed.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mykhaya import private_networks
from mykhaya.config import Settings
from mykhaya.models import PlatformSetting

SETTING_KEY = "location_services"
# Changing any of these changes where customer searches are sent: Owner only.
ENDPOINT_FIELDS = ("photon_scheme", "photon_host", "photon_port")


class LocationServicesSettings(BaseModel):
    """The stored PCC values. Defaults are the approved v1.3 proposals."""

    model_config = ConfigDict(extra="forbid")

    photon_enabled: bool = False
    # The private Photon destination (decision D-13): an IP literal (never a
    # hostname, so DNS cannot redirect it), an explicit port and the scheme.
    # The adapter adds the fixed /api path.
    photon_scheme: Literal["http", "https"] = "http"
    photon_host: str | None = Field(default=None, max_length=45)
    photon_port: int = Field(default=2322, ge=1, le=65535)
    min_query_length: int = Field(default=3, ge=3, le=10)
    debounce_ms: int = Field(default=450, ge=250, le=1500)
    max_results: int = Field(default=5, ge=1, le=5)
    photon_timeout_ms: int = Field(default=1500, ge=500, le=5000)
    per_actor_per_minute: int = Field(default=20, ge=1, le=600)
    per_home_per_minute: int = Field(default=60, ge=1, le=2000)
    photon_per_second: int = Field(default=20, ge=1, le=200)

    @field_validator("photon_host")
    @classmethod
    def private_ip_literal(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        address = private_networks.literal_address(value.strip())
        if address is None or not private_networks.is_private(address):
            raise ValueError("The Photon server must be a private IP address.")
        return str(address)


def endpoint_problem(cfg: LocationServicesSettings, settings: Settings) -> str | None:
    """Why the Photon destination cannot be used, in operator language, or None."""
    if not cfg.photon_host:
        return "No Photon server is configured."
    address = private_networks.literal_address(cfg.photon_host)
    if address is None or not private_networks.is_private(address):
        return "The Photon server must be a private IP address."
    network_policy = private_networks.policy(settings)
    if network_policy.status == "missing":
        return "MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS is not set for this environment."
    if network_policy.status == "invalid":
        return "MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS is invalid, so nothing is allowed."
    if not network_policy.allows(address):
        return "The Photon server is outside this environment's allowed private networks."
    return None


def photon_base_url(cfg: LocationServicesSettings, settings: Settings) -> str | None:
    """The effective Photon base URL, or None: a missing or invalid allowlist,
    or a destination outside it, disables Photon (fail closed). Never a
    fallback destination."""
    if endpoint_problem(cfg, settings) is not None:
        return None
    address = private_networks.literal_address(cfg.photon_host or "")
    assert address is not None
    host = f"[{address}]" if address.version == 6 else str(address)
    return f"{cfg.photon_scheme}://{host}:{cfg.photon_port}"


def photon_configured(cfg: LocationServicesSettings, settings: Settings) -> bool:
    return photon_base_url(cfg, settings) is not None


def ceiling_errors(value: LocationServicesSettings, settings: Settings) -> list[str]:
    """Values above a deployment ceiling. PCC refuses to store them."""
    problems: list[str] = []
    checks = (
        ("photon_timeout_ms", value.photon_timeout_ms, settings.location_max_photon_timeout_ms),
        (
            "per_actor_per_minute",
            value.per_actor_per_minute,
            settings.location_max_actor_per_minute,
        ),
        ("per_home_per_minute", value.per_home_per_minute, settings.location_max_home_per_minute),
        ("photon_per_second", value.photon_per_second, settings.location_max_photon_per_second),
    )
    for name, requested, ceiling in checks:
        if requested > ceiling:
            problems.append(f"{name} cannot exceed the deployment limit of {ceiling}")
    return problems


def effective(value: LocationServicesSettings, settings: Settings) -> LocationServicesSettings:
    """Stored values capped by the deployment ceilings (defence in depth: a
    ceiling lowered by redeployment applies even to an older stored row)."""
    return value.model_copy(
        update={
            "photon_timeout_ms": min(
                value.photon_timeout_ms, settings.location_max_photon_timeout_ms
            ),
            "per_actor_per_minute": min(
                value.per_actor_per_minute, settings.location_max_actor_per_minute
            ),
            "per_home_per_minute": min(
                value.per_home_per_minute, settings.location_max_home_per_minute
            ),
            "photon_per_second": min(
                value.photon_per_second, settings.location_max_photon_per_second
            ),
        }
    )


def parse_stored(value: Any) -> LocationServicesSettings:
    """The stored row's value, or the defaults. A malformed row fails closed
    (Photon disabled) rather than erroring every request."""
    if isinstance(value, dict) and "value" in value:
        value = value["value"]
    if not isinstance(value, dict):
        return LocationServicesSettings()
    try:
        return LocationServicesSettings.model_validate(value)
    except ValidationError:
        return LocationServicesSettings(photon_enabled=False)


async def load(db: AsyncSession, settings: Settings) -> LocationServicesSettings:
    row = await db.scalar(select(PlatformSetting).where(PlatformSetting.key == SETTING_KEY))
    return effective(parse_stored(row.value if row else None), settings)
