"""Location Services Release B.1, Batch 0: the Photon quality report attributes
each fixture's outcome through MyKhaya's real normaliser. Synthetic evidence
only; no network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mykhaya.tools import photon_quality_report as report

EXPECTED = [{"label": "Target", "lat": 51.5, "lon": -0.12, "tolerance_km": 1.0}]


def feature(lat: float, lon: float, **props: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": props,
    }


def far(n: int) -> list[dict[str, Any]]:
    return [feature(40.0 + i, 10.0, name=f"Elsewhere {i}") for i in range(n)]


TARGET = feature(51.5, -0.12, name="Target place")
# A point with nothing MyKhaya can name (only a country): still dropped.
UNNAMED = feature(51.5, -0.12, country="United Kingdom")
# Postcode-only results are kept since the F-3 fallback (§21.17).
POSTCODE_ONLY = feature(51.5, -0.12, postcode="SW1A 1AA")


def evidence(variants: dict[str, list[dict[str, Any]] | str], expected: list | None = None) -> dict:
    results = []
    for name, features in variants.items():
        if isinstance(features, str):
            results.append({"fixture_id": "f", "variant": name, "error": features})
        else:
            results.append({"fixture_id": "f", "variant": name, "features": features})
    return {
        "format": report.FORMAT,
        "generated_at": "2026-12-14T00:00:00+00:00",
        "status": {"http_status": 200, "json": {"status": "Ok", "import_date": "2026-12-08"}},
        "fixtures": [
            {
                "id": "f",
                "category": "test",
                "query": "q",
                "country": "GB",
                "expected": EXPECTED if expected is None else expected,
            }
        ],
        "results": results,
    }


def cause(data: dict) -> str:
    return report.analyse(data)["fixtures"][0]["cause"]


def test_found_in_top_five_is_ok() -> None:
    assert cause(evidence({report.BASELINE: [*far(2), TARGET]})) == "ok"


def test_beyond_top_five_but_in_wide_results_is_result_limit() -> None:
    data = evidence({report.BASELINE: far(5), report.WIDE: [*far(7), TARGET]})
    assert cause(data) == "result_limit"
    finding = report.analyse(data)["fixtures"][0]
    assert finding["variants"][report.WIDE]["kept_rank"] == 8


def test_country_filter_brings_it_into_top_five_is_geographic_context() -> None:
    data = evidence(
        {report.BASELINE: far(5), report.WIDE: far(15), report.COUNTRY: [far(1)[0], TARGET]}
    )
    assert cause(data) == "geographic_context"


def test_language_only_improvement_is_language() -> None:
    data = evidence({report.BASELINE: far(5), report.LANG: [TARGET]})
    assert cause(data) == "language"


def test_postcode_only_results_are_now_kept() -> None:
    assert cause(evidence({report.BASELINE: [POSTCODE_ONLY, *far(2)]})) == "ok"


def test_returned_but_dropped_by_mykhaya_is_parsing() -> None:
    data = evidence({report.BASELINE: [UNNAMED, *far(2)]})
    assert cause(data) == "mykhaya_parsing"
    finding = report.analyse(data)["fixtures"][0]["variants"][report.BASELINE]
    assert finding["raw_rank"] == 1 and finding["kept_rank"] is None
    assert finding["dropped_by_normaliser"] is True


def test_absent_everywhere_is_not_returned() -> None:
    assert cause(evidence({report.BASELINE: far(5), report.WIDE: far(15)})) == "not_returned"


def test_failed_baseline_is_request_failed() -> None:
    assert cause(evidence({report.BASELINE: "connectivity"})) == "request_failed"


def test_fixture_without_expectation_is_unscored() -> None:
    assert cause(evidence({report.BASELINE: far(5)}, expected=[])) == "unscored"


def test_any_listed_candidate_counts_for_duplicate_names() -> None:
    expected = [
        {"label": "First", "lat": 10.0, "lon": 10.0, "tolerance_km": 1.0},
        {"label": "Second", "lat": 51.5, "lon": -0.12, "tolerance_km": 1.0},
    ]
    data = evidence({report.BASELINE: [TARGET]}, expected=expected)
    analysed = report.analyse(data)["fixtures"][0]
    assert analysed["cause"] == "ok" and analysed["matched_label"] == "Second"


def test_status_shape_and_summary_are_reported() -> None:
    analysed = report.analyse(evidence({report.BASELINE: [TARGET]}))
    assert analysed["status"]["keys"] == ["import_date", "status"]
    assert analysed["summary"] == {"ok": 1}
    text = report.render_text(analysed)
    assert "import_date" in text and "ok 1" in text


def test_rejects_unknown_files() -> None:
    with pytest.raises(ValueError):
        report.analyse({"format": "something-else"})


def test_cli_writes_json_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "evidence.json"
    output = tmp_path / "report.json"
    source.write_text(json.dumps(evidence({report.BASELINE: [TARGET]})), encoding="utf-8")
    assert report.main(["--input", str(source), "--json", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["summary"] == {"ok": 1}
    assert "Photon quality report" in capsys.readouterr().out
    assert report.main(["--input", str(tmp_path / "missing.json")]) == 2
