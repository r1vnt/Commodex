"""Command-line interface (commodex-convert / python -m commodex.core.units) tests."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import pytest

from commodex.core.units.cli import main, run_cli


def test_cli_convert_signed_position_metadata_and_json():
    out = io.StringIO()
    rc = run_cli(["convert", "1000", "bbl", "metric_ton", "--assay", "CrudeAssay.brent", "--metadata", "--json"], stdout=out)
    assert rc == 0
    payload = json.loads(out.getvalue())
    assert payload["classification"] == "assay_dependent"
    assert float(payload["quantity"]["magnitude"]) > 130.0

    # Signed short PositionQuantity via --position
    out_pos = io.StringIO()
    rc_pos = run_cli(["convert", "-500", "bbl", "metric_ton", "--assay", "crude_oil_brent", "--position"], stdout=out_pos)
    assert rc_pos == 0
    assert out_pos.getvalue().strip().startswith("-")

    # Plain JSON output without --metadata
    out_json = io.StringIO()
    assert run_cli(["convert", "2", "metric_ton", "kg", "--json"], stdout=out_json) == 0
    assert float(json.loads(out_json.getvalue())["m"]) == 2000.0


def test_cli_parse_inspect_explain_identifier_schema_and_error_exit_codes():
    out = io.StringIO()
    assert run_cli(["parse", "75.50 $/bbl", "--json"], stdout=out) == 0
    assert json.loads(out.getvalue())["u"] == "USD / oil_barrel"

    out_txt = io.StringIO()
    assert run_cli(["parse", "100 bbl"], stdout=out_txt) == 0
    assert "oil_barrel" in out_txt.getvalue()

    # Inspect supported vs unsupported routes
    out_insp = io.StringIO()
    assert run_cli(["inspect", "bbl", "metric_ton", "--assay", "CrudeAssay.brent", "--json"], stdout=out_insp) == 0
    assert json.loads(out_insp.getvalue())["supported"] is True
    assert run_cli(["inspect", "bbl", "metric_ton"], stdout=io.StringIO()) == 1

    # Explain non-fungible certificate conversion
    out_expl = io.StringIO()
    assert run_cli(["explain", "EUA", "UKA", "--json"], stdout=out_expl) == 0
    assert json.loads(out_expl.getvalue())["error_code"] == "IncompatibleCommodityError"

    # Identifier lookup
    out_id = io.StringIO()
    assert run_cli(["id", "CO1 Comdty", "--vendor", "bloomberg"], stdout=out_id) == 0
    assert json.loads(out_id.getvalue())[0]["commodity_id"] == "crude_oil_brent"

    # JSON Schema export
    out_sch = io.StringIO()
    assert run_cli(["schema", "CrudeAssay"], stdout=out_sch) == 0
    assert json.loads(out_sch.getvalue())["title"] == "CrudeAssay"

    # Domain error returns exit code 1 and writes message to stderr
    err = io.StringIO()
    assert run_cli(["convert", "-10", "bbl", "liter"], stdout=io.StringIO(), stderr=err) == 1
    assert "InvalidPhysicalStateError" in err.getvalue()

    assert run_cli(["schema", "UnknownSchemaName"], stdout=io.StringIO(), stderr=io.StringIO()) == 1
    assert run_cli(["convert", "1", "bbl", "mt", "--assay", "NoSuchClass.foo"], stdout=io.StringIO(), stderr=io.StringIO()) == 1

    with pytest.raises(SystemExit) as exc_info:
        main(["convert", "1", "kg", "g"])
    assert exc_info.value.code == 0


def test_python_m_commodex_units_module_entrypoint():
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "commodex.core.units", "convert", "1", "metric_ton", "kg"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert "1000" in proc.stdout
