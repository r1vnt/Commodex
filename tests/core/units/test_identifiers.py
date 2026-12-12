"""Commodity identifier validation, resolution, and crosswalk contracts (HS, ISIN, FIGI, vendor)."""
from __future__ import annotations

from decimal import Decimal as D
import pytest

import commodex.core.units as u
from commodex.core.units.advanced import (
    CommodityIdentifierCatalog,
    CommodityIdentifierRecord,
    DEFAULT_IDENTIFIER_CATALOG,
    IdentifierScheme,
    compute_figi_check_digit,
    compute_isin_check_digit,
    crosswalk_identifier,
    default_assay_for_identifier,
    hs_heading_6,
    normalize_hs_code,
    resolve_identifier,
    validate_figi,
    validate_isin,
)


def test_hs_code_normalization_and_heading_extraction():
    assert normalize_hs_code("270900") == "2709.00"
    assert normalize_hs_code("2709.00") == "2709.00"
    assert normalize_hs_code("2709.00.10") == "2709.00.10"
    assert normalize_hs_code("2709001000") == "2709.00.1000"
    assert hs_heading_6("2709001000") == "2709.00"
    with pytest.raises(TypeError):
        normalize_hs_code(270900)  # type: ignore[arg-type]
    for bad in ("2709", "2709001", "ABCD.00"):
        with pytest.raises(ValueError):
            normalize_hs_code(bad)


def test_isin_check_digit_and_validation_iso6166():
    # US0378331005 is the classic ISO 6166 Luhn mod-10 check-digit test vector
    assert compute_isin_check_digit("US037833100") == "5"
    assert validate_isin("us0378331005") == "US0378331005"
    with pytest.raises(TypeError):
        validate_isin(None)  # type: ignore[arg-type]
    for bad in ("US0378331004", "120378331005", "US03783310", "US037833100A"):
        with pytest.raises(ValueError):
            validate_isin(bad)
    with pytest.raises(ValueError):
        compute_isin_check_digit("SHORT")


def test_figi_check_digit_and_openfigi_rules():
    stem = "BBG000B9XRY"
    chk = compute_figi_check_digit(stem)
    full = stem + chk
    assert validate_figi(full.lower()) == full
    with pytest.raises(TypeError):
        validate_figi(123)  # type: ignore[arg-type]
    # Disallowed prefix BS/BM/GG/GB/GH/KY/VG, vowels A/E/I/O/U, wrong length, wrong check digit
    for bad in ("BSG000B9XRY0", "BAG000B9XRY0", "B1G000B9XRY0", "BBG000B9XRY", full[:-1] + str((int(chk) + 1) % 10)):
        with pytest.raises(ValueError):
            validate_figi(bad)
    with pytest.raises(ValueError):
        compute_figi_check_digit("BAD")


def test_default_catalog_resolution_and_crosswalks():
    assert len(DEFAULT_IDENTIFIER_CATALOG.commodity_ids()) == 13
    brent_recs = resolve_identifier("CO1 Comdty", scheme="vendor", vendor="bloomberg")
    assert len(brent_recs) == 1
    brent = brent_recs[0]
    assert brent.commodity_id == "crude_oil_brent"

    # Crosswalk Bloomberg -> ISIN -> FIGI -> Reuters RIC -> HS -> Commodex
    isin = crosswalk_identifier("CO1 Comdty", "isin", source_vendor="bloomberg")[0]
    figi = crosswalk_identifier(isin, IdentifierScheme.FIGI, source_scheme="isin")[0]
    ric = crosswalk_identifier(figi, "vendor", source_scheme=IdentifierScheme.FIGI, target_vendor="reuters_ric")[0]
    all_vendors = crosswalk_identifier("crude_oil_brent", "vendor")
    hs = crosswalk_identifier(ric, "hs")[0]
    cid = crosswalk_identifier(isin, "commodex")[0]
    assert ric == "LCOc1"
    assert "BRN" in all_vendors
    assert hs == "2709.00"
    assert cid == "crude_oil_brent"

    # Auto-detection across Commodex ID, ISIN, FIGI, 8-digit HS subheading, and vendor ticker
    assert resolve_identifier("crude_oil_wti")[0].commodity_id == "crude_oil_wti"
    assert resolve_identifier(isin)[0].commodity_id == "crude_oil_brent"
    assert resolve_identifier(figi)[0].commodity_id == "crude_oil_brent"
    assert resolve_identifier("2711.21.00")[0].commodity_id == "natural_gas_henry_hub"
    assert len(resolve_identifier("2709.00")) == 2  # Both Brent and WTI share 6-digit HS 2709.00


def test_default_assay_for_all_registered_benchmarks_and_error_contracts():
    for cid in DEFAULT_IDENTIFIER_CATALOG.commodity_ids():
        if cid == "eu_allowance":
            with pytest.raises(u.MissingAssayError):
                default_assay_for_identifier(cid)
        else:
            assay = default_assay_for_identifier(cid)
            assert assay is not None

    # End-to-end conversion from Bloomberg ticker -> Brent assay -> metric tons
    assay = default_assay_for_identifier("PCAAS00", vendor="platts")
    mt = u.convert(u.Q_(D(1000), "bbl"), "metric_ton", assay=assay)
    assert mt.magnitude > D(130)

    # Ambiguous 6-digit HS code raises AmbiguousUnitError
    with pytest.raises(u.AmbiguousUnitError):
        default_assay_for_identifier("2709.00", scheme="hs")


def test_catalog_registration_validation_and_unknown_lookups():
    cat = CommodityIdentifierCatalog()
    rec = CommodityIdentifierRecord(
        commodity_id="custom_zinc",
        name="SHG Zinc",
        sector="metals",
        canonical_unit="metric_ton",
        hs_codes=("7901.11",),
        isins=("GB00B15KY87"[:11] + compute_isin_check_digit("GB00B15KY87"[:11]),),
        figis=("BBG000B9XKN"[:11] + compute_figi_check_digit("BBG000B9XKN"[:11]),),
        vendor_codes={"lme": ("ZS",)},
    )
    cat.register(rec)
    with pytest.raises(ValueError, match="already registered"):
        cat.register(rec)
    cat.register(rec, overwrite=True)
    assert cat.get("custom_zinc").name == "SHG Zinc"

    with pytest.raises(TypeError):
        cat.register("not_a_record")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CommodityIdentifierRecord(commodity_id="", name="x", sector="metals", canonical_unit="kg")
    with pytest.raises(ValueError):
         resolve_identifier("   ")
    for scheme, token in (
        ("commodex", "missing_id"),
        ("isin", "US0378331005"),
        ("figi", "BBG000BLNNH6"),
        ("hs", "9999.99"),
        (None, "TOTALLY_UNKNOWN_CODE"),
    ):
        with pytest.raises(KeyError):
            cat.resolve(token, scheme=scheme)
