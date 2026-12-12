"""Location Services: snapshot rules, recurrence semantics (decision D-8),
endpoint validation and settings ceilings. Pure unit tests (no database)."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from location_support import location_test_settings
from pydantic import ValidationError

from mykhaya.location import config as location_config
from mykhaya.location.snapshot import (
    LocationChangeError,
    LocationSnapshot,
    effective_location,
    exception_mode,
    parse_snapshot,
    resolve_event_location,
    resolve_occurrence_location,
    snapshot_public,
)
from mykhaya.models import LocationMode

NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)


def place(name: str = "Riverside Leisure Centre", lat: float = 53.8) -> LocationSnapshot:
    return LocationSnapshot(
        provider="photon",
        name=name,
        address="1 River Lane, Leeds",
        lat=lat,
        lon=-1.55,
        precision="exact",
        ref="W123",
        selected_at=NOW,
    )


SERIES = place().stored()
OTHER = place("Town Hall", lat=53.79).stored()


def exception(mode: str, text: str | None, snapshot: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(location_mode=mode, location_text=text, location_snapshot=snapshot)


# --- Snapshot model -------------------------------------------------------------------


def test_snapshot_is_strict_bounded_and_finite() -> None:
    assert place().stored()["attribution"] == ["osm"]
    for bad in (
        {"lat": 91},
        {"lon": -181},
        {"lat": math.nan},
        {"lon": math.inf},
        {"name": ""},
        {"name": "x" * 201},
        {"address": "x" * 513},
        {"attribution": ("unknown-source",)},
        {"provider": "nominatim"},
    ):
        with pytest.raises(ValidationError):
            LocationSnapshot.model_validate({**SERIES, **bad})
    with pytest.raises(ValidationError):
        LocationSnapshot.model_validate({**SERIES, "raw": {"provider": "payload"}})


def test_malformed_stored_snapshots_are_ignored_not_fatal() -> None:
    assert parse_snapshot(None) is None
    assert parse_snapshot({"lat": "not a place"}) is None
    assert snapshot_public({"provider": "photon"}) is None
    public = snapshot_public(SERIES)
    assert public is not None
    assert public["attribution"] == [
        {"text": "© OpenStreetMap contributors", "url": "https://www.openstreetmap.org/copyright"}
    ]
    assert set(public) == {
        "name",
        "address",
        "latitude",
        "longitude",
        "precision",
        "provider",
        "attribution",
    }


# --- Whole events -------------------------------------------------------------------


def test_legacy_clients_keep_the_place_only_while_the_label_is_unchanged() -> None:
    kept = resolve_event_location(
        intent=None,
        requested_text="Pool",
        current_text="Pool",
        current_snapshot=SERIES,
        selected=None,
    )
    assert (kept.text, kept.snapshot) == ("Pool", SERIES)
    changed = resolve_event_location(
        intent=None,
        requested_text="Pool B",
        current_text="Pool",
        current_snapshot=SERIES,
        selected=None,
    )
    assert (changed.text, changed.snapshot) == ("Pool B", None)
    cleared = resolve_event_location(
        intent=None,
        requested_text=None,
        current_text="Pool",
        current_snapshot=SERIES,
        selected=None,
    )
    assert (cleared.text, cleared.snapshot) == (None, None)


def test_explicit_rename_keeps_the_place_and_manual_or_clear_drop_it() -> None:
    renamed = resolve_event_location(
        intent="unchanged",
        requested_text="Swimming",
        current_text="Riverside",
        current_snapshot=SERIES,
        selected=None,
    )
    assert (renamed.text, renamed.snapshot) == ("Swimming", SERIES)
    blank = resolve_event_location(
        intent="unchanged",
        requested_text="  ",
        current_text="Riverside",
        current_snapshot=SERIES,
        selected=None,
    )
    assert (blank.text, blank.snapshot) == (None, None)
    manual = resolve_event_location(
        intent="manual",
        requested_text="Grandma's house",
        current_text="Riverside",
        current_snapshot=SERIES,
        selected=None,
    )
    assert (manual.text, manual.snapshot) == ("Grandma's house", None)
    cleared = resolve_event_location(
        intent="clear",
        requested_text="ignored",
        current_text="Riverside",
        current_snapshot=SERIES,
        selected=None,
    )
    assert (cleared.text, cleared.snapshot) == (None, None)


def test_select_needs_a_resolved_place_and_defaults_the_label_to_its_name() -> None:
    chosen = place("Town Hall")
    selected = resolve_event_location(
        intent="select",
        requested_text=None,
        current_text=None,
        current_snapshot=None,
        selected=chosen,
    )
    assert selected.text == "Town Hall"
    assert selected.snapshot == chosen.stored()
    labelled = resolve_event_location(
        intent="select",
        requested_text="Council",
        current_text=None,
        current_snapshot=None,
        selected=chosen,
    )
    assert labelled.text == "Council"
    with pytest.raises(LocationChangeError):
        resolve_event_location(
            intent="select",
            requested_text="x",
            current_text=None,
            current_snapshot=None,
            selected=None,
        )
    kept = resolve_event_location(
        intent="reset",
        requested_text=None,
        current_text="Pool",
        current_snapshot=SERIES,
        selected=None,
    )
    assert (kept.text, kept.snapshot) == ("Pool", SERIES)


# --- Recurring occurrences (D-8) -------------------------------------------------------


def test_effective_location_distinguishes_inherit_replace_and_clear() -> None:
    assert effective_location("Pool", SERIES, None).snapshot == SERIES
    inherited = effective_location("Pool", SERIES, exception("inherit", None))
    assert (inherited.text, inherited.snapshot, inherited.mode) == (
        "Pool",
        SERIES,
        LocationMode.inherit,
    )
    replaced = effective_location("Pool", SERIES, exception("replace", "Hall", OTHER))
    assert (replaced.text, replaced.snapshot) == ("Hall", OTHER)
    cleared = effective_location("Pool", SERIES, exception("clear", None))
    assert (cleared.text, cleared.snapshot, cleared.mode) == (None, None, LocationMode.clear)


def test_legacy_inherit_rows_with_their_own_label_mean_replace() -> None:
    # Written before location_mode existed, or by an older API mid-deployment.
    assert exception_mode("inherit", "Old label") == LocationMode.replacement
    assert exception_mode("inherit", "") == LocationMode.replacement
    assert exception_mode("inherit", None) == LocationMode.inherit
    legacy = effective_location("Pool", SERIES, exception("inherit", "Old label"))
    assert (legacy.text, legacy.snapshot) == ("Old label", None)


def _occurrence(intent, text, existing=None, selected=None, clear_allowed=True):  # type: ignore[no-untyped-def]
    return resolve_occurrence_location(
        intent=intent,
        requested_text=text,
        series_text="Pool",
        series_snapshot=SERIES,
        existing=existing,
        selected=selected,
        clear_allowed=clear_allowed,
    )


def test_untouched_occurrence_inherits_and_reset_restores_inheritance() -> None:
    assert _occurrence("unchanged", "Pool").mode == LocationMode.inherit
    kept = _occurrence("unchanged", "Hall", existing=exception("replace", "Hall", OTHER))
    assert (kept.mode, kept.text, kept.snapshot) == (LocationMode.replacement, "Hall", OTHER)
    still_clear = _occurrence("unchanged", None, existing=exception("clear", None))
    assert still_clear.mode == LocationMode.clear
    reset = _occurrence("reset", "anything", existing=exception("replace", "Hall", OTHER))
    assert (reset.mode, reset.text, reset.snapshot) == (LocationMode.inherit, None, None)


def test_occurrence_rename_copies_the_series_place_without_a_provider_call() -> None:
    renamed = _occurrence("unchanged", "Pool (lane 3)")
    assert (renamed.mode, renamed.text, renamed.snapshot) == (
        LocationMode.replacement,
        "Pool (lane 3)",
        SERIES,
    )


def test_occurrence_replace_manual_select_and_clear_are_atomic() -> None:
    manual = _occurrence("manual", "Grandma's")
    assert (manual.mode, manual.text, manual.snapshot) == (
        LocationMode.replacement,
        "Grandma's",
        None,
    )
    chosen = place("Town Hall")
    picked = _occurrence("select", None, selected=chosen)
    assert (picked.mode, picked.text, picked.snapshot) == (
        LocationMode.replacement,
        "Town Hall",
        chosen.stored(),
    )
    cleared = _occurrence("clear", "ignored")
    assert (cleared.mode, cleared.text, cleared.snapshot) == (LocationMode.clear, None, None)
    with pytest.raises(LocationChangeError):
        _occurrence("manual", "   ")
    with pytest.raises(LocationChangeError):
        _occurrence("unchanged", "", existing=exception("replace", "Hall", OTHER))


def test_explicit_clear_is_refused_until_it_is_allowed() -> None:
    with pytest.raises(LocationChangeError):
        _occurrence("clear", None, clear_allowed=False)


def test_legacy_occurrence_edits_keep_exact_pre_feature_semantics() -> None:
    # NULL means inherit; any label (even the series one) is an override.
    assert _occurrence(None, None).mode == LocationMode.inherit
    same = _occurrence(None, "Pool")
    assert (same.mode, same.text, same.snapshot) == (LocationMode.replacement, "Pool", SERIES)
    other = _occurrence(None, "Hall")
    assert (other.mode, other.text, other.snapshot) == (LocationMode.replacement, "Hall", None)


# --- Endpoint validation and ceilings -------------------------------------------------------


@pytest.mark.parametrize(
    ("host", "accepted"),
    [
        ("10.255.0.3", "10.255.0.3"),
        (" 10.255.0.3 ", "10.255.0.3"),
        ("fd00::5", "fd00::5"),
        ("", None),
        ("   ", None),
    ],
)
def test_photon_host_accepts_private_ip_literals_only(host: str, accepted: str | None) -> None:
    value = location_config.LocationServicesSettings(photon_host=host)
    assert value.photon_host == accepted


@pytest.mark.parametrize(
    "host",
    [
        "photon.internal",  # hostnames could be re-pointed by DNS
        "8.8.8.8",  # public address
        "127.0.0.1",  # loopback: MyKhaya's own containers
        "169.254.169.254",  # link-local metadata
        "10.255.0.3:2322",  # the port is its own field
        "http://10.255.0.3",
        "10.255.0.3/api",
    ],
)
def test_photon_host_refuses_anything_but_a_private_ip_literal(host: str) -> None:
    with pytest.raises(ValidationError):
        location_config.LocationServicesSettings(photon_host=host)


@pytest.mark.parametrize("port", [0, 65536, -1])
def test_photon_port_is_bounded(port: int) -> None:
    with pytest.raises(ValidationError):
        location_config.LocationServicesSettings(photon_host="10.255.0.3", photon_port=port)


@pytest.mark.parametrize(
    ("allowlist", "host", "scheme", "port", "expected"),
    [
        ('["10.255.0.0/24"]', "10.255.0.3", "http", 2322, "http://10.255.0.3:2322"),
        ('["10.255.0.0/24"]', "10.255.0.3", "https", 8443, "https://10.255.0.3:8443"),
        ('["fd00::/64"]', "fd00::5", "http", 2322, "http://[fd00::5]:2322"),
        (
            "10.255.0.0/24, 192.168.50.0/24",
            "192.168.50.4",
            "http",
            2322,
            "http://192.168.50.4:2322",
        ),
        # Fail closed: allowlist missing, invalid, or not covering the host.
        (None, "10.255.0.3", "http", 2322, None),
        ("", "10.255.0.3", "http", 2322, None),
        ('["10.255.0.0/24", "8.8.8.0/24"]', "10.255.0.3", "http", 2322, None),
        ('["not-a-network"]', "10.255.0.3", "http", 2322, None),
        ('{"networks": "10.0.0.0/8"}', "10.255.0.3", "http", 2322, None),
        ('["10.9.0.0/24"]', "10.255.0.3", "http", 2322, None),
        ('["10.255.0.0/24"]', None, "http", 2322, None),
    ],
)
def test_photon_destination_must_be_inside_the_private_service_allowlist(
    allowlist: str | None, host: str | None, scheme: str, port: int, expected: str | None
) -> None:
    settings = location_test_settings(private_service_allowed_networks=allowlist)
    cfg = location_config.LocationServicesSettings(
        photon_host=host,
        photon_scheme=scheme,  # type: ignore[arg-type]
        photon_port=port,
    )
    assert location_config.photon_base_url(cfg, settings) == expected
    assert (location_config.endpoint_problem(cfg, settings) is None) == (expected is not None)


def test_a_malformed_stored_destination_fails_closed() -> None:
    stored = location_config.parse_stored(
        {"value": {"photon_enabled": True, "photon_host": "8.8.8.8"}}
    )
    assert stored.photon_enabled is False
    assert stored.photon_host is None


def test_pcc_settings_are_bounded_and_capped_by_deployment_ceilings() -> None:
    settings = location_test_settings(
        location_max_actor_per_minute=10, location_max_photon_timeout_ms=1000
    )
    value = location_config.LocationServicesSettings(
        per_actor_per_minute=30, photon_timeout_ms=2000
    )
    assert location_config.ceiling_errors(value, settings) == [
        "photon_timeout_ms cannot exceed the deployment limit of 1000",
        "per_actor_per_minute cannot exceed the deployment limit of 10",
    ]
    capped = location_config.effective(value, settings)
    assert (capped.per_actor_per_minute, capped.photon_timeout_ms) == (10, 1000)
    with pytest.raises(ValidationError):
        location_config.LocationServicesSettings(min_query_length=2)
    with pytest.raises(ValidationError):
        location_config.LocationServicesSettings(max_results=6)
    with pytest.raises(ValidationError):
        location_config.LocationServicesSettings(geoapify_enabled=True)
    # A malformed stored row fails closed (Photon off), never errors.
    assert (
        location_config.parse_stored({"value": {"photon_enabled": "yes", "x": 1}}).photon_enabled
        is False
    )
    assert location_config.parse_stored(None) == location_config.LocationServicesSettings()
