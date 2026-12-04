"""Commodity identifier interoperability across HS, ISIN, FIGI, and vendor schemes."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
import re
from types import MappingProxyType
from typing import Any


class IdentifierScheme(StrEnum):
    """Supported international and market-vendor commodity identifier schemes."""

    COMMODEX = "commodex"
    HS = "hs"
    ISIN = "isin"
    FIGI = "figi"
    VENDOR = "vendor"


_HS_DIGITS_RE = re.compile(r"^\d{6}(?:\d{2}|\d{4})?$")
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}\d$")
_FIGI_FORBIDDEN_PREFIXES = frozenset({"BS", "BM", "GG", "GB", "GH", "KY", "VG"})
_FIGI_CONSONANTS = "BCDFGHJKLMNPQRSTVWXYZ"
_FIGI_ALPHANUM = _FIGI_CONSONANTS + "0123456789"


def normalize_hs_code(code: str) -> str:
    """Validate and normalize a WCO Harmonized System (6-, 8-, or 10-digit) code."""
    if not isinstance(code, str):
        raise TypeError(f"HS code must be a string, got {type(code).__name__}.")
    digits = code.strip().replace(".", "").replace(" ", "").replace("-", "")
    if not _HS_DIGITS_RE.fullmatch(digits):
        raise ValueError(f"Invalid HS code {code!r}; expected 6, 8, or 10 digits (e.g. '2709.00').")
    if len(digits) == 6:
        return f"{digits[:4]}.{digits[4:6]}"
    if len(digits) == 8:
        return f"{digits[:4]}.{digits[4:6]}.{digits[6:8]}"
    return f"{digits[:4]}.{digits[4:6]}.{digits[6:10]}"


def hs_heading_6(code: str) -> str:
    """Extract the canonical 6-digit WCO Harmonized System subheading ('XXXX.XX')."""
    norm = normalize_hs_code(code)
    return norm[:7]


def compute_isin_check_digit(prefix_11: str) -> str:
    """Compute the ISO 6166 Luhn mod-10 check digit for an 11-character ISIN stem."""
    if not isinstance(prefix_11, str):
        raise TypeError("ISIN prefix must be a string.")
    stem = prefix_11.strip().upper()
    if len(stem) != 11 or not stem[:2].isalpha() or not stem.isalnum():
        raise ValueError(f"Invalid 11-character ISIN stem: {prefix_11!r}.")
    expanded = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in stem)
    total = 0
    for idx, ch in enumerate(reversed(expanded)):
        val = int(ch)
        if idx % 2 == 0:
            val *= 2
        total += (val // 10) + (val % 10)
    return str((10 - (total % 10)) % 10)


def validate_isin(code: str) -> str:
    """Validate an ISO 6166 12-character ISIN including its Luhn check digit."""
    if not isinstance(code, str):
        raise TypeError(f"ISIN must be a string, got {type(code).__name__}.")
    cleaned = code.strip().upper()
    if not _ISIN_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid ISIN format {code!r}; expected 2 letters + 9 alphanumeric + 1 check digit.")
    expected = compute_isin_check_digit(cleaned[:11])
    if cleaned[-1] != expected:
        raise ValueError(f"Invalid ISIN check digit in {code!r}: expected {expected}, got {cleaned[-1]}.")
    return cleaned


def compute_figi_check_digit(prefix_11: str) -> str:
    """Compute the OpenFIGI mod-10 check digit for an 11-character FIGI stem."""
    if not isinstance(prefix_11, str):
        raise TypeError("FIGI stem must be a string.")
    stem = prefix_11.strip().upper()
    if len(stem) != 11:
        raise ValueError(f"FIGI stem must be 11 characters, got {prefix_11!r}.")
    if stem[:2] in _FIGI_FORBIDDEN_PREFIXES or not all(ch in _FIGI_CONSONANTS for ch in stem[:2]):
        raise ValueError(f"Invalid FIGI country/issuer prefix in {prefix_11!r}.")
    if stem[2] != "G":
        raise ValueError(f"Third character of FIGI must be 'G', got {stem[2]!r}.")
    if not all(ch in _FIGI_ALPHANUM for ch in stem[3:]):
        raise ValueError(f"FIGI stem {prefix_11!r} contains disallowed vowels or symbols.")
    total = 0
    for idx, ch in enumerate(stem):
        val = (ord(ch) - 55) if ch.isalpha() else int(ch)
        if idx % 2 == 1:
            val *= 2
        total += (val // 10) + (val % 10)
    return str((10 - (total % 10)) % 10)


def validate_figi(code: str) -> str:
    """Validate an OpenFIGI 12-character Financial Instrument Global Identifier."""
    if not isinstance(code, str):
        raise TypeError(f"FIGI must be a string, got {type(code).__name__}.")
    cleaned = code.strip().upper()
    if len(cleaned) != 12 or not cleaned[-1].isdigit():
        raise ValueError(f"Invalid FIGI length or check-digit character: {code!r}.")
    expected = compute_figi_check_digit(cleaned[:11])
    if cleaned[-1] != expected:
        raise ValueError(f"Invalid FIGI check digit in {code!r}: expected {expected}, got {cleaned[-1]}.")
    return cleaned


@dataclass(frozen=True, slots=True)
class CommodityIdentifierRecord:
    """Cross-scheme identifier record linking physical HS codes and financial tickers."""

    commodity_id: str
    name: str
    sector: str
    canonical_unit: str
    hs_codes: tuple[str, ...] = ()
    isins: tuple[str, ...] = ()
    figis: tuple[str, ...] = ()
    vendor_codes: Mapping[str, tuple[str, ...]] = MappingProxyType({})
    default_assay_id: str | None = None

    def __post_init__(self) -> None:
        if not self.commodity_id or not self.commodity_id.strip():
            raise ValueError("commodity_id must be a non-empty string.")
        object.__setattr__(self, "hs_codes", tuple(normalize_hs_code(c) for c in self.hs_codes))
        object.__setattr__(self, "isins", tuple(validate_isin(c) for c in self.isins))
        object.__setattr__(self, "figis", tuple(validate_figi(c) for c in self.figis))
        frozen_vendors: dict[str, tuple[str, ...]] = {}
        for vendor, codes in self.vendor_codes.items():
            v_key = vendor.strip().lower()
            if not v_key:
                raise ValueError("Vendor namespace must be non-empty.")
            raw_tuple = (codes,) if isinstance(codes, str) else tuple(codes)
            cleaned_codes = tuple(c.strip() for c in raw_tuple if isinstance(c, str) and c.strip())
            if not cleaned_codes:
                raise ValueError(f"Vendor {vendor!r} must have at least one non-empty ticker.")
            frozen_vendors[v_key] = cleaned_codes
        object.__setattr__(self, "vendor_codes", MappingProxyType(frozen_vendors))


class CommodityIdentifierCatalog:
    """Immutable-snapshot or extensible registry mapping HS, ISIN, FIGI, and vendor tickers."""

    def __init__(self, records: Iterable[CommodityIdentifierRecord] = ()) -> None:
        self._by_id: dict[str, CommodityIdentifierRecord] = {}
        for rec in records:
            self.register(rec)

    def register(self, record: CommodityIdentifierRecord, *, overwrite: bool = False) -> None:
        if not isinstance(record, CommodityIdentifierRecord):
            raise TypeError("Expected CommodityIdentifierRecord.")
        if record.commodity_id in self._by_id and not overwrite:
            raise ValueError(f"Commodity {record.commodity_id!r} is already registered.")
        self._by_id[record.commodity_id] = record

    @property
    def records(self) -> tuple[CommodityIdentifierRecord, ...]:
        return tuple(self._by_id.values())

    def commodity_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._by_id))

    def get(self, commodity_id: str) -> CommodityIdentifierRecord:
        if commodity_id not in self._by_id:
            raise KeyError(f"Unknown commodity_id: {commodity_id!r}.")
        return self._by_id[commodity_id]

    def resolve(
        self,
        identifier: str,
        *,
        scheme: IdentifierScheme | str | None = None,
        vendor: str | None = None,
    ) -> tuple[CommodityIdentifierRecord, ...]:
        """Resolve an identifier to matching CommodityIdentifierRecord entries.

         Note that 6-digit HS headings (e.g. '2709.00' petroleum oils) may match
        multiple benchmark grades (Brent, WTI), so a tuple of matches is returned.
        """
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError("identifier must be a non-empty string.")
        raw = identifier.strip()
        sel_scheme = IdentifierScheme(scheme.strip().lower()) if isinstance(scheme, str) else scheme

        if sel_scheme in (None, IdentifierScheme.COMMODEX) and raw in self._by_id:
            return (self._by_id[raw],)
        if sel_scheme == IdentifierScheme.COMMODEX:
            raise KeyError(f"Unknown Commodex commodity_id: {raw!r}.")

        matches: list[CommodityIdentifierRecord] = []
        if sel_scheme in (None, IdentifierScheme.ISIN):
            try:
                norm_isin = validate_isin(raw)
                matches.extend(r for r in self._by_id.values() if norm_isin in r.isins)
                if sel_scheme == IdentifierScheme.ISIN:
                    if not matches:
                        raise KeyError(f"Unregistered ISIN: {norm_isin!r}.")
                    return tuple(matches)
            except ValueError:
                if sel_scheme == IdentifierScheme.ISIN:
                    raise

        if sel_scheme in (None, IdentifierScheme.FIGI):
            try:
                norm_figi = validate_figi(raw)
                matches.extend(r for r in self._by_id.values() if norm_figi in r.figis and r not in matches)
                if sel_scheme == IdentifierScheme.FIGI:
                    if not matches:
                        raise KeyError(f"Unregistered FIGI: {norm_figi!r}.")
                    return tuple(matches)
            except ValueError:
                if sel_scheme == IdentifierScheme.FIGI:
                    raise

        if sel_scheme in (None, IdentifierScheme.HS):
            try:
                norm_hs = normalize_hs_code(raw)
                h6 = hs_heading_6(norm_hs)
                for rec in self._by_id.values():
                    if (norm_hs in rec.hs_codes or any(hs_heading_6(c) == h6 for c in rec.hs_codes)) and rec not in matches:
                        matches.append(rec)
                if sel_scheme == IdentifierScheme.HS:
                    if not matches:
                        raise KeyError(f"Unregistered HS code: {norm_hs!r}.")
                    return tuple(matches)
            except ValueError:
                if sel_scheme == IdentifierScheme.HS:
                    raise

        if sel_scheme in (None, IdentifierScheme.VENDOR):
            v_filter = vendor.strip().lower() if vendor else None
            upper_raw = raw.upper()
            for rec in self._by_id.values():
                for v_name, tickers in rec.vendor_codes.items():
                    if v_filter is not None and v_name != v_filter:
                        continue
                    if any(t.upper() == upper_raw for t in tickers) and rec not in matches:
                        matches.append(rec)

        if not matches:
            raise KeyError(f"Could not resolve commodity identifier {identifier!r}.")
        return tuple(matches)

    def crosswalk(
        self,
        identifier: str,
        target_scheme: IdentifierScheme | str,
        *,
        source_scheme: IdentifierScheme | str | None = None,
        source_vendor: str | None = None,
        target_vendor: str | None = None,
    ) -> tuple[str, ...]:
        """Translate an identifier from one scheme/vendor to another."""
        tgt = IdentifierScheme(target_scheme.strip().lower()) if isinstance(target_scheme, str) else target_scheme
        records = self.resolve(identifier, scheme=source_scheme, vendor=source_vendor)
        out: list[str] = []
        for rec in records:
            if tgt == IdentifierScheme.COMMODEX:
                items: Iterable[str] = (rec.commodity_id,)
            elif tgt == IdentifierScheme.HS:
                items = rec.hs_codes
            elif tgt == IdentifierScheme.ISIN:
                items = rec.isins
            elif tgt == IdentifierScheme.FIGI:
                items = rec.figis
            else:
                if target_vendor is not None:
                    items = rec.vendor_codes.get(target_vendor.strip().lower(), ())
                else:
                    items = [code for codes in rec.vendor_codes.values() for code in codes]
            for item in items:
                if item not in out:
                    out.append(item)
        return tuple(out)


def _figi(stem11: str) -> str:
    return stem11 + compute_figi_check_digit(stem11)


def _isin(stem11: str) -> str:
    return stem11 + compute_isin_check_digit(stem11)


DEFAULT_IDENTIFIER_CATALOG = CommodityIdentifierCatalog((
    CommodityIdentifierRecord(
        commodity_id="crude_oil_brent",
        name="Brent Blend Crude Oil",
        sector="energy",
        canonical_unit="oil_barrel",
        hs_codes=("2709.00",),
        isins=(_isin("XC000967740"),),
        figis=(_figi("BBG000B9XRY"),),
        vendor_codes={"bloomberg": ("CO1 Comdty", "BCOMCO"), "reuters_ric": ("LCOc1",), "ice": ("BRN",), "platts": ("PCAAS00",)},
        default_assay_id="CrudeAssay.brent",
    ),
    CommodityIdentifierRecord(
        commodity_id="crude_oil_wti",
        name="WTI Light Sweet Crude Oil",
        sector="energy",
        canonical_unit="oil_barrel",
        hs_codes=("2709.00",),
        isins=(_isin("US12573F108"),),
        figis=(_figi("BBG000B9WJ7"),),
        vendor_codes={"bloomberg": ("CL1 Comdty",), "reuters_ric": ("CLc1",), "cmegroup": ("CL",), "argus": ("WTI-CUSH",)},
        default_assay_id="CrudeAssay.wti",
    ),
    CommodityIdentifierRecord(
        commodity_id="natural_gas_henry_hub",
        name="Henry Hub Natural Gas",
        sector="energy",
        canonical_unit="MMBtu_it",
        hs_codes=("2711.21",),
        isins=(_isin("US629491101"),),
        figis=(_figi("BBG000B9XVV"),),
        vendor_codes={"bloomberg": ("NG1 Comdty",), "reuters_ric": ("NGc1",), "cmegroup": ("NG",)},
        default_assay_id="GasAssay.henry_hub",
    ),
    CommodityIdentifierRecord(
        commodity_id="lng_cargo_standard",
        name="Liquefied Natural Gas (LNG)",
        sector="energy",
        canonical_unit="MMBtu_it",
        hs_codes=("2711.11",),
        isins=(_isin("XC000A0AE07"),),
        figis=(_figi("BBG00263WC6"),),
        vendor_codes={"bloomberg": ("JKM1 Comdty",), "reuters_ric": ("JKMc1",), "platts": ("AAOVQ00",)},
        default_assay_id="GasAssay.jkm_lng",
    ),
    CommodityIdentifierRecord(
        commodity_id="thermal_coal_api2",
        name="API2 CIF ARA Thermal Coal",
        sector="energy",
        canonical_unit="metric_ton",
        hs_codes=("2701.12",),
        isins=(_isin("XC000A0BM64"),),
        figis=(_figi("BBG000BH4R7"),),
        vendor_codes={"bloomberg": ("XW1 Comdty",), "ice": ("ATW",), "argus": ("API2",)},
        default_assay_id="CoalAssay.api2_cif_ara",
    ),
    CommodityIdentifierRecord(
        commodity_id="iron_ore_62fe",
        name="Iron Ore Fines 62% Fe CFR Qingdao",
        sector="metals",
        canonical_unit="dmt",
        hs_codes=("2601.11",),
        isins=(_isin("SG999901526"),),
        figis=(_figi("BBG005P7Q88"),),
        vendor_codes={"bloomberg": ("SCO1 Comdty",), "sgx": ("FEF",), "platts": ("IODBZ00",)},
        default_assay_id="OreAssay.iron_ore_62fe",
    ),
    CommodityIdentifierRecord(
        commodity_id="copper_grade_a",
        name="LME Grade A Copper Cathode",
        sector="metals",
        canonical_unit="metric_ton",
        hs_codes=("7403.11",),
        isins=(_isin("GB00B15KXQ8"),),
        figis=(_figi("BBG000B9XKN"),),
        vendor_codes={"bloomberg": ("LP1 Comdty", "HG1 Comdty"), "reuters_ric": ("CMCU3",), "lme": ("CA",)},
        default_assay_id="RefinedMetalAssay.lme_copper_cathode",
    ),
    CommodityIdentifierRecord(
        commodity_id="gold_bullion",
        name="LBMA Fine Gold Bullion",
        sector="metals",
        canonical_unit="troy_ounce",
        hs_codes=("7108.12",),
        isins=(_isin("XC000965515"),),
        figis=(_figi("BBG000CRF6Q"),),
        vendor_codes={"bloomberg": ("XAU Curncy", "GC1 Comdty"), "reuters_ric": ("XAU=",), "cmegroup": ("GC",)},
        default_assay_id="BullionAssay.lbma_gold_good_delivery",
    ),
    CommodityIdentifierRecord(
        commodity_id="corn_no2_yellow",
        name="CBOT No. 2 Yellow Corn",
        sector="agriculture",
        canonical_unit="bushel",
        hs_codes=("1005.90",),
        isins=(_isin("XC000A0AEZK"),),
        figis=(_figi("BBG000B9X7P"),),
        vendor_codes={"bloomberg": ("C 1 Comdty",), "reuters_ric": ("Cc1",), "cmegroup": ("ZC",)},
        default_assay_id="GrainAssay.corn_56lb",
    ),
    CommodityIdentifierRecord(
        commodity_id="wheat_srw",
        name="CBOT Soft Red Winter Wheat",
        sector="agriculture",
        canonical_unit="bushel",
        hs_codes=("1001.99",),
        isins=(_isin("GB00B15KY76"),),
        figis=(_figi("BBG000B9X8Y"),),
        vendor_codes={"bloomberg": ("W 1 Comdty",), "reuters_ric": ("Wv1",), "cmegroup": ("ZW",)},
        default_assay_id="GrainAssay.wheat_60lb",
    ),
    CommodityIdentifierRecord(
        commodity_id="soybeans_no2",
        name="CBOT No. 2 Yellow Soybeans",
        sector="agriculture",
        canonical_unit="bushel",
        hs_codes=("1201.90",),
        isins=(_isin("GB00B15KY21"),),
        figis=(_figi("BBG000B9X96"),),
        vendor_codes={"bloomberg": ("S 1 Comdty",), "reuters_ric": ("Sc1",), "cmegroup": ("ZS",)},
        default_assay_id="GrainAssay.soybeans_60lb",
    ),
    CommodityIdentifierRecord(
        commodity_id="raw_sugar_no11",
        name="ICE Raw Sugar No. 11",
        sector="agriculture",
        canonical_unit="pound",
        hs_codes=("1701.14",),
        isins=(_isin("GB00B15KY65"),),
        figis=(_figi("BBG000B9XCF"),),
        vendor_codes={"bloomberg": ("SB1 Comdty",), "reuters_ric": ("SBc1",), "ice": ("SB",)},
        default_assay_id="SoftsAssay.raw_sugar_no11",
    ),
    CommodityIdentifierRecord(
        commodity_id="eu_allowance",
        name="EU ETS Carbon Allowance (EUA)",
        sector="environmental",
        canonical_unit="EUA",
        hs_codes=(),
        isins=(_isin("XC000A0C4KJ"),),
        figis=(_figi("BBG000H6HNW"),),
        vendor_codes={"bloomberg": ("MO1 Comdty",), "reuters_ric": ("CFI2Zc1",), "ice": ("EUA",)},
        default_assay_id=None,
    ),
))


def resolve_identifier(
    identifier: str,
    *,
    scheme: IdentifierScheme | str | None = None,
    vendor: str | None = None,
    catalog: CommodityIdentifierCatalog = DEFAULT_IDENTIFIER_CATALOG,
) -> tuple[CommodityIdentifierRecord, ...]:
    """Resolve an HS, ISIN, FIGI, vendor ticker, or Commodex ID via ``catalog``."""
    return catalog.resolve(identifier, scheme=scheme, vendor=vendor)


def crosswalk_identifier(
    identifier: str,
    target_scheme: IdentifierScheme | str,
    *,
    source_scheme: IdentifierScheme | str | None = None,
    source_vendor: str | None = None,
    target_vendor: str | None = None,
    catalog: CommodityIdentifierCatalog = DEFAULT_IDENTIFIER_CATALOG,
) -> tuple[str, ...]:
    """Crosswalk an identifier across HS, ISIN, FIGI, vendor, and Commodex namespaces."""
    return catalog.crosswalk(
        identifier,
        target_scheme,
        source_scheme=source_scheme,
        source_vendor=source_vendor,
        target_vendor=target_vendor,
    )


def default_assay_for_identifier(
    identifier: str,
    *,
    scheme: IdentifierScheme | str | None = None,
    vendor: str | None = None,
    catalog: CommodityIdentifierCatalog = DEFAULT_IDENTIFIER_CATALOG,
) -> Any:
    """Resolve a unique benchmark assay object for an identifier (raises on ambiguous HS headings)."""
    from commodex.core.units.exceptions import AmbiguousUnitError, MissingAssayError
    import commodex.core.units as cu
    from commodex.core.units import advanced as adv

    records = catalog.resolve(identifier, scheme=scheme, vendor=vendor)
    if len(records) > 1:
        ids = [r.commodity_id for r in records]
        raise AmbiguousUnitError(
            f"Identifier {identifier!r} matches multiple benchmark commodities {ids}; specify ISIN, FIGI, or vendor ticker."
        )
    rec = records[0]
    if not rec.default_assay_id:
        raise MissingAssayError(f"Commodity {rec.commodity_id!r} does not define a physical benchmark assay.")
    if rec.default_assay_id == "RefinedMetalAssay.lme_copper_cathode":
        from decimal import Decimal
        from commodex.core.units.assays.metals.refined_metals import RefinedMetalAssay
        from commodex.core.units.composition import ElementComposition
        from commodex.core.units.registry import ureg

        return RefinedMetalAssay(
            name="LME Grade A Copper Cathode",
            metal="Cu",
            composition=ElementComposition({"Cu": Decimal("0.9999")}, normalize=False),
            density=ureg.Quantity(Decimal("8960"), "kg / m**3"),
        )
    cls_name, factory_name = rec.default_assay_id.split(".", 1)
    cls = getattr(cu, cls_name, None) or getattr(adv, cls_name)
    return getattr(cls, factory_name)()


__all__ = (
    "CommodityIdentifierCatalog",
    "CommodityIdentifierRecord",
    "DEFAULT_IDENTIFIER_CATALOG",
    "IdentifierScheme",
    "compute_figi_check_digit",
    "compute_isin_check_digit",
    "crosswalk_identifier",
    "default_assay_for_identifier",
    "hs_heading_6",
    "normalize_hs_code",
    "resolve_identifier",
    "validate_figi",
    "validate_isin",
)
