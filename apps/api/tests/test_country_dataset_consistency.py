"""MyKhaya has one authoritative country dataset,
packages/shared-types/src/iso-3166-1.json, which the web app imports directly.
The API runtime image cannot read packages/, so mykhaya.countries carries a
copy. This test fails on any difference between the two (codes, names, search
aliases or order), so they can never drift apart
(docs/architecture/location-services.md §21.15, D-25, O-2).

Unlike the optional colour-palette check, this one never skips: the isolated
test image copies the dataset in (apps/api/Dockerfile, test stage), and a
full checkout has it in place.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from mykhaya.countries import COUNTRIES, COUNTRY_CODES, COUNTRY_NAMES

RELATIVE = Path("packages") / "shared-types" / "src" / "iso-3166-1.json"


def _dataset_path() -> Path:
    here = Path(__file__).resolve()
    candidates = [here.parent.parent / RELATIVE]  # test image: /build/packages/...
    if len(here.parents) > 3:
        candidates.append(here.parents[3] / RELATIVE)  # checkout: <repo>/packages/...
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise AssertionError(f"Authoritative country dataset not found; looked in {candidates}")


def _dataset() -> list[dict[str, object]]:
    data = json.loads(_dataset_path().read_text(encoding="utf-8"))
    countries = data["countries"]
    assert isinstance(countries, list)
    return countries


def test_api_copy_matches_the_authoritative_dataset_exactly() -> None:
    authoritative = [
        (row["code"], row["name"], tuple(row.get("aliases") or ())) for row in _dataset()
    ]
    assert list(COUNTRIES) == authoritative


def test_dataset_is_well_formed() -> None:
    rows = _dataset()
    codes = [row["code"] for row in rows]
    assert len(codes) == 249, "ISO 3166-1 has 249 officially assigned alpha-2 codes"
    assert len(set(codes)) == len(codes)
    assert codes == sorted(codes)
    for row in rows:
        assert set(row) == {"code", "name", "aliases"}
        assert isinstance(row["code"], str) and re.fullmatch(r"[A-Z]{2}", row["code"])
        assert isinstance(row["name"], str) and row["name"].strip() == row["name"] != ""
        aliases = row["aliases"]
        assert isinstance(aliases, list) and all(
            isinstance(alias, str) and alias.strip() for alias in aliases
        )
    names = [row["name"] for row in rows]
    assert len(set(names)) == len(names)


def test_derived_lookups() -> None:
    assert len(COUNTRY_CODES) == 249
    assert COUNTRY_NAMES["GB"] == "United Kingdom"
    assert COUNTRY_NAMES["IE"] == "Ireland"
