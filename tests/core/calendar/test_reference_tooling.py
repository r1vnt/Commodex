"""Offline source capture is audit evidence, never a licence or authority grant."""

import importlib.util
import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

import pytest

from commodex.core.calendar.exchanges.coverage import reference_coverage_report
from commodex.core.calendar.serialisation import loads

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "calendar_reference_tools", ROOT / "scripts/calendar/reference_tools.py"
)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def capture(path, output, **changes):
    return tool.capture(
        path,
        **(
            {
                "source_id": "EXAMPLE.NOTICE",
                "source_url": "https://example.invalid/notice",
                "retrieved_at": "2026-12-10T12:00:00Z",
                "published_at": "2026-12-09",
                "output_root": output,
            }
            | changes
        ),
    )


def test_capture_retains_exact_bytes_unknown_rights_and_every_retrieval(tmp_path):
    raw = tmp_path / "notice.json"
    raw.write_bytes(b'{"literal": "source"}\r\n')
    output = tmp_path / "archive"
    first = capture(raw, output)
    second = capture(raw, output, retrieved_at="2026-12-11T12:00:00Z")
    assert first["source_document_hash"] == sha256(raw.read_bytes()).hexdigest()
    assert first["source_published_at"] == "2026-12-09"
    assert first["publication_precision"] == "date"
    assert (
        first["verification_status"] == "unverified"
        and first["redistribution_status"] == "unknown"
    )
    assert second["retrieved_at"] != first["retrieved_at"]
    records = list((output / "raw/EXAMPLE.NOTICE").glob("*.metadata.json"))
    assert len(records) == 2
    assert {json.loads(p.read_text())["retrieved_at"] for p in records} == {
        first["retrieved_at"],
        second["retrieved_at"],
    }
    assert (
        output / "raw/EXAMPLE.NOTICE" / (first["source_document_hash"] + ".json")
    ).read_bytes() == raw.read_bytes()


@pytest.mark.parametrize(
    "changes",
    [
        {"source_id": ".."},
        {"source_id": "../out"},
        {"source_id": "/absolute"},
        {"source_id": "a" * 129},
        {"source_url": "file:///secret"},
        {"retrieved_at": "2026-12-10T12:00:00"},
        {"published_at": "2026-12-09T12:00:00"},
        {"redistribution_status": "public_url_means_free"},
    ],
)
def test_source_capture_rejects_unsafe_or_ambiguous_metadata(tmp_path, changes):
    path = tmp_path / "source.txt"
    path.write_text("source")
    with pytest.raises(ValueError):
        capture(path, tmp_path / "out", **changes)


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_verification_requires_nonempty_unique_expected_cases_and_keeps_discrepancies(
    tmp_path,
):
    actual = write_json(
        tmp_path / "actual.json", {"records": [{"record_id": "R", "close": "17:00"}]}
    )
    fixture = {
        "source": {"url": "https://example.invalid/official"},
        "independent_expected_values": True,
        "cases": [{"record_id": "R", "expected": {"close": "17:00"}}],
    }
    expected = write_json(tmp_path / "expected.json", fixture)
    options = {
        "reviewer": "Human comparison fixture",
        "reviewed_at": "2026-12-10T13:00:00Z",
    }
    assert (
        tool.verify(actual, expected, **options)["verification_status"]
        == "source_checked"
    )
    fixture["cases"][0]["expected"]["close"] = "18:00"
    write_json(expected, fixture)
    result = tool.verify(actual, expected, **options)
    assert not result["matches"] and result["verification_status"] == "conflicting"
    assert result["discrepancies"][0]["actual"] == "17:00"
    for cases in ([], [{"record_id": "R", "expected": {}}], fixture["cases"] * 2):
        write_json(expected, fixture | {"cases": cases})
        with pytest.raises(ValueError):
            tool.verify(actual, expected, **options)
    actual.write_text('{"records": [], "records": []}')
    with pytest.raises(ValueError, match="Duplicate"):
        tool.verify(actual, expected, **options)


def test_generated_report_distinguishes_case_evidence_from_verified_schedules():
    report = reference_coverage_report()
    assert report["counts"]["venues_discovered"] == 130
    assert report["counts"]["source_checked_expiry_cases"] == 5
    assert (
        report["counts"]["products_verified"]
        == report["counts"]["session_schedules_verified"]
        == 0
    )
    brent = next(
        row for row in report["product_support"] if row["product_id"] == "ICE.BRENT"
    )
    assert brent["activities"]["expiry"] == "partial_source_checked"
    assert brent["activities"]["sessions"] == "partial_source_checked"
    assert all(row["mic"] == "pending" for row in report["product_support"])


def test_mic_cli_normalises_csv_and_preserves_date_only_publication_without_invention(
    tmp_path,
):
    csv = tmp_path / "mic.csv"
    csv.write_text(
        "MIC,OPERATING MIC,OPRT/SGMT,MARKET NAME-INSTITUTION DESCRIPTION,STATUS,ISO COUNTRY CODE (ISO 3166)\n"
        "TEST,TEST,OPRT,Synthetic MIC,ACTIVE,GB\n",
        encoding="utf-8",
    )
    output = tmp_path / "normalised.json"
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            str(ROOT / "scripts/calendar/import_mic_registry.py"),
            str(csv),
            "--source-url",
            "https://www.iso20022.org/market-identifier-codes",
            "--retrieved-at",
            "2026-12-10T13:00:00Z",
            "--published-at",
            "2026-12-09",
            "--output-root",
            str(tmp_path / "archive"),
            "--normalised-output",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    restored = loads(output.read_text())
    assert restored["records"][0].mic == "TEST"
    assert restored["records"][0].metadata.published_at is None
    assert restored["source_provenance"]["publication_precision"] == "date"
    assert restored["source_provenance"]["source_published_at"] == "2026-12-09"


def test_normaliser_and_cli_entry_points_use_repository_tools(tmp_path):
    source = write_json(
        tmp_path / "empty.json", {"schema_version": "1.0", "records": []}
    )
    assert loads(tool.normalize(source)).records == ()
    scripts = sorted((ROOT / "scripts/calendar").glob("*.py"))
    for script in scripts:
        result = subprocess.run(
            [sys.executable, "-B", str(script), "--help"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, script.name + ": " + result.stderr
