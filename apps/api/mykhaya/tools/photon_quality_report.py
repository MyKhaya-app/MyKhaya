"""Analyse Photon search-quality evidence (Location Services Release B.1,
Batch 0; docs/architecture/location-services.md §21.6).

Input is the file written by ``infrastructure/photon/photon_quality_check.py``,
which the Owner runs against the private Photon server. It holds public
fixture searches and public geographic data only. This tool runs in the API
environment so it can feed every recorded feature through MyKhaya's own
adapter (``mykhaya.location.photon.normalise_feature``). It sends no request
anywhere.

For each fixture it finds where an expected place appears in each variant,
raw and after MyKhaya's normalisation, and attributes a miss to one cause:

* ``ok``: shown in MyKhaya's current top 5 (baseline variant).
* ``result_limit``: present in the 15-result variants but outside the top 5.
* ``geographic_context``: in the top 5 only when filtered to the fixture's
  country.
* ``language``: in the top 5 only with ``lang=en``.
* ``mykhaya_parsing``: Photon returned it but MyKhaya's normaliser drops it.
* ``not_returned``: in no variant (OSM coverage, dataset freshness, or
  ranking beyond 15; the report cannot tell these apart).
* ``request_failed``: the baseline request failed.
* ``unscored``: the fixture has no expected place.

Usage (API container or the isolated test stack):
    python -m mykhaya.tools.photon_quality_report --input photon-quality.json \\
        [--json report.json]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from mykhaya.location.photon import normalise_feature

FORMAT = "mykhaya-photon-quality"
BASELINE = "baseline_limit5"
WIDE = "limit15"
COUNTRY = "limit15_country"
LANG = "limit15_lang_en"
COUNTRY_LANG = "limit15_country_lang_en"
SHOWN = 5


@dataclass
class VariantFinding:
    raw_rank: int | None
    kept_rank: int | None
    dropped_by_normaliser: bool
    result_count: int
    error: str | None
    latency_ms: int | None


@dataclass
class FixtureFinding:
    fixture_id: str
    category: str
    query: str
    cause: str
    matched_label: str | None = None
    variants: dict[str, VariantFinding] = field(default_factory=dict)


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _point(feature: Any) -> tuple[float, float] | None:
    geometry = feature.get("geometry") if isinstance(feature, dict) else None
    coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        return None
    lon, lat = coordinates[0], coordinates[1]
    if isinstance(lon, bool) or isinstance(lat, bool):
        return None
    if not isinstance(lon, (int, float)) or not isinstance(lat, (int, float)):
        return None
    return float(lat), float(lon)


def _matches(lat: float, lon: float, expected: list[dict[str, Any]]) -> str | None:
    for candidate in expected:
        if _distance_km(lat, lon, candidate["lat"], candidate["lon"]) <= candidate["tolerance_km"]:
            return str(candidate.get("label") or "expected place")
    return None


def _variant(
    result: dict[str, Any], expected: list[dict[str, Any]]
) -> tuple[VariantFinding, str | None]:
    features = result.get("features") or []
    raw_rank: int | None = None
    kept_rank: int | None = None
    dropped = False
    label: str | None = None
    kept = 0
    for index, feature in enumerate(features, start=1):
        normalised = normalise_feature(feature)
        if normalised is not None:
            kept += 1
        point = _point(feature)
        hit = _matches(*point, expected) if point and expected else None
        if hit and raw_rank is None:
            raw_rank, label = index, hit
            if normalised is None:
                dropped = True
            else:
                kept_rank = kept
    return (
        VariantFinding(
            raw_rank=raw_rank,
            kept_rank=kept_rank,
            dropped_by_normaliser=dropped,
            result_count=len(features),
            error=result.get("error"),
            latency_ms=result.get("latency_ms"),
        ),
        label,
    )


def _shown(finding: VariantFinding | None) -> bool:
    return bool(finding and finding.kept_rank is not None and finding.kept_rank <= SHOWN)


def _cause(variants: dict[str, VariantFinding], scored: bool) -> str:
    if not scored:
        return "unscored"
    baseline = variants.get(BASELINE)
    if baseline is None or baseline.error:
        return "request_failed"
    if _shown(baseline):
        return "ok"
    if any(finding.dropped_by_normaliser for finding in variants.values()):
        return "mykhaya_parsing"
    if _shown(variants.get(COUNTRY)) or _shown(variants.get(COUNTRY_LANG)):
        return "geographic_context"
    if _shown(variants.get(LANG)):
        return "language"
    if any(finding.kept_rank is not None for finding in variants.values()):
        return "result_limit"
    return "not_returned"


def analyse(evidence: dict[str, Any]) -> dict[str, Any]:
    if evidence.get("format") != FORMAT:
        raise ValueError("Not a MyKhaya Photon quality evidence file.")
    fixtures = {fixture["id"]: fixture for fixture in evidence.get("fixtures", [])}
    by_fixture: dict[str, dict[str, dict[str, Any]]] = {}
    for result in evidence.get("results", []):
        by_fixture.setdefault(result.get("fixture_id"), {})[result.get("variant")] = result
    findings: list[FixtureFinding] = []
    for fixture_id, fixture in fixtures.items():
        expected = fixture.get("expected") or []
        finding = FixtureFinding(
            fixture_id=fixture_id,
            category=str(fixture.get("category", "")),
            query=str(fixture.get("query", "")),
            cause="unscored",
        )
        for variant, result in by_fixture.get(fixture_id, {}).items():
            variant_finding, label = _variant(result, expected)
            finding.variants[variant] = variant_finding
            finding.matched_label = finding.matched_label or label
        finding.cause = _cause(finding.variants, bool(expected))
        findings.append(finding)
    status = evidence.get("status") or {}
    status_json = status.get("json") if isinstance(status, dict) else None
    return {
        "generated_at": evidence.get("generated_at"),
        "status": {
            "error": status.get("error") if isinstance(status, dict) else "missing",
            "keys": sorted(status_json) if isinstance(status_json, dict) else None,
            "json": status_json if isinstance(status_json, dict) else None,
        },
        "summary": dict(Counter(finding.cause for finding in findings)),
        "by_category": {
            category: dict(Counter(f.cause for f in findings if f.category == category))
            for category in sorted({f.category for f in findings})
        },
        "fixtures": [asdict(finding) for finding in findings],
    }


def render_text(report: dict[str, Any]) -> str:
    lines = [f"Photon quality report (evidence generated {report['generated_at']})", ""]
    status = report["status"]
    if status["error"]:
        lines.append(f"Photon /status: error {status['error']}")
    else:
        lines.append(f"Photon /status: keys {status['keys']}: {status['json']}")
    lines.append("")
    lines.append("Causes: " + ", ".join(f"{k} {v}" for k, v in sorted(report["summary"].items())))
    lines.append("")
    for category, causes in report["by_category"].items():
        lines.append(f"{category}: " + ", ".join(f"{k} {v}" for k, v in sorted(causes.items())))
    lines.append("")
    header = f"{'fixture':28} {'cause':19} {'base':>5} {'wide':>5} {'ctry':>5} {'en':>5}"
    lines.append(header)
    for finding in report["fixtures"]:
        ranks = []
        for variant in (BASELINE, WIDE, COUNTRY, LANG):
            data = finding["variants"].get(variant)
            if data is None:
                ranks.append("-")
            elif data["error"]:
                ranks.append("err")
            else:
                ranks.append(str(data["kept_rank"]) if data["kept_rank"] else "x")
        lines.append(
            f"{finding['fixture_id'][:28]:28} {finding['cause']:19} "
            + " ".join(f"{rank:>5}" for rank in ranks)
        )
    lines.append("")
    lines.append("Ranks are positions after MyKhaya's normaliser; x = not found; err = failed.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyse Photon quality evidence.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--json", type=Path, help="also write the full report as JSON")
    args = parser.parse_args(argv)
    try:
        evidence = json.loads(args.input.read_text(encoding="utf-8"))
        report = analyse(evidence)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(render_text(report))
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
