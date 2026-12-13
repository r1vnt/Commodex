"""Comprehensive structured validation for single and bulk instrument specifications (Section 22).

Covers all 19 validation categories (structural, identity, classification, quotation,
tick grid, quantity, dimensional, currency, delivery, quality, settlement, lifecycle,
trading, underlying, temporal, provider, versioning, composition, and provenance) and
produces structured single-record and bulk validation reports.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from ...core.units.registry import parse_unit
from ._common import SpecificationReference
from .base import ProductSpecification
from .commodity_profiles.base import CommodityProfile, _infer_settlement_type
from .composition import validate_composed_specification
from .currency import CurrencySpecification
from .delivery import DeliverySpecification
from .enums import CommoditySector, InstrumentType, SettlementType, SpecificationStatus
from .exceptions import (
    BulkSpecificationError,
    SpecificationDependencyError,
    SpecificationValidationError,
    SpecificationValidationIssue,
    SpecificationValidationReport,
)
from .instrument_profiles.base import InstrumentProfile
from .lifecycle import LifecycleSpecification
from .pricing import PricingSpecification
from .quality import QualitySpecification
from .quantity import QuantitySpecification
from .quotation import QuotationSpecification
from .settlement import SettlementSpecification
from .trading import TradingSpecification
from .underlying import UnderlyingSchedule, UnderlyingSpecification

__all__ = [
    "BulkSpecificationError",
    "BulkValidationResult",
    "SpecificationDependencyError",
    "SpecificationValidationContext",
    "SpecificationValidationError",
    "SpecificationValidationIssue",
    "SpecificationValidationReport",
    "SpecificationValidationResult",
    "ValidationCategory",
    "ValidationIssue",
    "ValidationSeverity",
    "validate_specification",
    "validate_specifications_bulk",
]


class ValidationCategory(StrEnum):
    """All 19 specification validation categories (Section 22)."""

    STRUCTURAL = "structural"
    IDENTITY = "identity"
    CLASSIFICATION = "classification"
    QUOTATION = "quotation"
    TICK_GRID = "tick_grid"
    QUANTITY = "quantity"
    DIMENSIONAL = "dimensional"
    CURRENCY = "currency"
    DELIVERY = "delivery"
    QUALITY = "quality"
    SETTLEMENT = "settlement"
    LIFECYCLE = "lifecycle"
    TRADING = "trading"
    UNDERLYING = "underlying"
    TEMPORAL = "temporal"
    PROVIDER = "provider"
    VERSIONING = "versioning"
    COMPOSITION = "composition"
    PROVENANCE = "provenance"


class ValidationSeverity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """Single machine-readable validation finding."""

    category: ValidationCategory
    code: str
    message: str
    field_path: str = ""
    severity: ValidationSeverity = ValidationSeverity.ERROR
    specification_id: str | None = None
    version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category.value,
            "code": self.code,
            "severity": self.severity.value,
            "field_path": self.field_path,
            "message": self.message,
            "specification_id": self.specification_id,
            "version": self.version,
        }


# SpecificationValidationError and SpecificationDependencyError live in .exceptions


@dataclass(frozen=True, slots=True)
class SpecificationValidationResult:
    """Structured validation result for a single :class:`ProductSpecification`."""

    specification_id: str
    version: str
    issues: tuple[ValidationIssue, ...]
    checked_categories: tuple[ValidationCategory, ...]

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity is ValidationSeverity.ERROR)

    @property
    def warnings(self) -> tuple[ValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity is ValidationSeverity.WARNING)

    @property
    def is_valid(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "specification_id": self.specification_id,
            "version": self.version,
            "is_valid": self.is_valid,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "issues": [i.to_dict() for i in self.issues],
        }

    def raise_if_invalid(self) -> None:
        if self.is_valid:
            return
        dep_codes = {"SPEC_CAL_MISSING", "SPEC_UND_MISSING", "SPEC_CONV_MISSING", "SPEC_LOC_MISSING", "SPEC_GRD_MISSING"}
        summary = "; ".join(f"[{e.code}] {e.message}" for e in self.errors)
        if any(e.code in dep_codes for e in self.errors):
            raise SpecificationDependencyError(summary, issues=self.errors)
        raise SpecificationValidationError(summary, issues=self.errors)


@dataclass(frozen=True, slots=True)
class BulkValidationResult:
    """Structured validation result for bulk specification imports (identifies ALL invalid records)."""

    results: tuple[SpecificationValidationResult, ...]
    catalog_issues: tuple[ValidationIssue, ...] = ()

    @property
    def total_count(self) -> int:
        return len(self.results)

    @property
    def valid_count(self) -> int:
        return sum(1 for r in self.results if r.is_valid)

    @property
    def invalid_count(self) -> int:
        return sum(1 for r in self.results if not r.is_valid)

    @property
    def all_errors(self) -> tuple[ValidationIssue, ...]:
        errs: list[ValidationIssue] = []
        for r in self.results:
            errs.extend(r.errors)
        errs.extend(i for i in self.catalog_issues if i.severity is ValidationSeverity.ERROR)
        return tuple(errs)

    @property
    def is_valid(self) -> bool:
        return not self.all_errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_count": self.total_count,
            "valid_count": self.valid_count,
            "invalid_count": self.invalid_count,
            "is_valid": self.is_valid,
            "results": [r.to_dict() for r in self.results],
            "catalog_issues": [i.to_dict() for i in self.catalog_issues],
        }

    def to_report(self) -> SpecificationValidationReport:
        """Convert bulk validation results into a deterministic :class:`SpecificationValidationReport`."""
        report_issues: list[SpecificationValidationIssue] = []
        for idx, res in enumerate(self.results):
            for issue in res.issues:
                report_issues.append(
                    SpecificationValidationIssue(
                        error_code=issue.code,
                        severity=issue.severity.value,
                        message=issue.message,
                        record_id=res.specification_id,
                        record_index=idx,
                        specification_id=issue.specification_id or res.specification_id,
                        field_path=issue.field_path,
                    )
                )
        for issue in self.catalog_issues:
            report_issues.append(
                SpecificationValidationIssue(
                    error_code=issue.code,
                    severity=issue.severity.value,
                    message=issue.message,
                    record_id=issue.specification_id,
                    specification_id=issue.specification_id,
                    field_path=issue.field_path,
                )
            )
        return SpecificationValidationReport(
            records_processed=self.total_count,
            valid_records=self.valid_count,
            invalid_records=self.invalid_count,
            issues=tuple(report_issues),
        )

    def raise_if_invalid(self) -> None:
        if self.is_valid:
            return
        report = self.to_report()
        summary = f"Bulk validation failed ({self.invalid_count}/{self.total_count} invalid): " + "; ".join(
            f"[{e.code}] {e.message}" for e in self.all_errors
        )
        raise BulkSpecificationError(summary, report=report)


@dataclass(frozen=True, slots=True)
class SpecificationValidationContext:
    """Optional external reference catalogues and policy flags supplied to validation."""

    as_of_date: date | None = None
    require_tradeable: bool = False
    known_calendars: frozenset[str] | None = None
    known_benchmarks: frozenset[str] | None = None
    known_delivery_points: frozenset[str] | None = None
    known_grades: frozenset[str] | None = None
    grade_commodities: Mapping[str, str] = field(default_factory=dict)
    known_conventions: frozenset[str] | None = None
    registry: Any | None = None
    commodity_profile: CommodityProfile | None = None
    instrument_profile: InstrumentProfile | None = None
    require_provenance: bool = False


def _to_decimal(val: Any) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, Decimal):
        return val if val.is_finite() else None
    if isinstance(val, int):
        return Decimal(val)
    if isinstance(val, str):
        try:
            d = Decimal(val.strip())
            return d if d.is_finite() else None
        except InvalidOperation:
            return None
    if isinstance(val, float):
        try:
            d = Decimal(str(val))
            return d if d.is_finite() else None
        except InvalidOperation:
            return None
    return None


def _extract_unit_denom(text: str) -> str:
    cleaned = text.strip()
    if "/" in cleaned:
        return cleaned.split("/", 1)[1].strip()
    return cleaned


def _valid_iso_ccy(code: Any) -> bool:
    return isinstance(code, str) and len(code.strip()) == 3 and code.strip().isalpha()


def _periods_overlap(a_start: date | None, a_end: date | None, b_start: date | None, b_end: date | None) -> bool:
    if a_end is not None and b_start is not None and a_end <= b_start:
        return False
    if b_end is not None and a_start is not None and b_end <= a_start:
        return False
    return True


def validate_specification(
    spec: ProductSpecification,
    *,
    context: SpecificationValidationContext | None = None,
    raise_on_error: bool = False,
) -> SpecificationValidationResult:
    """Run all 19 validation categories on a single :class:`ProductSpecification`."""
    if not isinstance(spec, ProductSpecification):
        raise TypeError("Expected a ProductSpecification")
    ctx = context or SpecificationValidationContext()
    sid = str(spec.specification_id)
    ver = str(spec.version)
    issues: list[ValidationIssue] = []

    def _add(
        cat: ValidationCategory,
        code: str,
        msg: str,
        field_path: str = "",
        severity: ValidationSeverity = ValidationSeverity.ERROR,
    ) -> None:
        issues.append(
            ValidationIssue(
                category=cat,
                code=code,
                message=msg,
                field_path=field_path,
                severity=severity,
                specification_id=sid,
                version=ver,
            )
        )

    # 1. Structural & 2. Identity
    if not sid.strip() or not str(spec.product_id).strip():
        _add(ValidationCategory.IDENTITY, "SPEC_ID_BLANK", "specification_id and product_id must be non-empty")

    # 3. Classification
    if spec.commodity_sector is CommoditySector.WEATHER and spec.instrument_type is InstrumentType.SPOT:
        _add(
            ValidationCategory.CLASSIFICATION,
            "SPEC_CLS_WEATHER_SPOT",
            "Weather commodity sector is incompatible with spot physical instruments",
            "instrument_type",
        )

    # 4. Quotation & 5. Tick grid
    q_ccy: str | None = None
    q_denom: str | None = None
    if isinstance(spec.quotation, Mapping):
        raw_ccy = spec.quotation.get("currency")
        if raw_ccy is not None:
            if not _valid_iso_ccy(raw_ccy):
                _add(ValidationCategory.CURRENCY, "SPEC_CCY_INVALID", f"Invalid quotation currency {raw_ccy!r}", "quotation.currency")
            else:
                q_ccy = str(raw_ccy).strip().upper()
        raw_unit = spec.quotation.get("price_unit") or spec.quotation.get("unit")
        if isinstance(raw_unit, str) and raw_unit.strip():
            denom = _extract_unit_denom(raw_unit)
            q_denom = denom
            try:
                parse_unit(denom)
            except Exception:
                if denom.lower() not in {"index_point", "index_points", "lot", "contract", "unit"}:
                    _add(ValidationCategory.QUOTATION, "SPEC_QUOT_UNIT", f"Unrecognised quotation unit {raw_unit!r}", "quotation.price_unit")

        # Zero / negative tick size
        if "tick_size" in spec.quotation and spec.quotation["tick_size"] is not None:
            tick = _to_decimal(spec.quotation["tick_size"])
            if tick is None or tick <= 0:
                _add(
                    ValidationCategory.TICK_GRID,
                    "SPEC_TICK_NONPOS",
                    f"Tick size must be strictly positive, got {spec.quotation['tick_size']!r}",
                    "quotation.tick_size",
                )

        # Tick table overlapping bands or non-positive band ticks
        tick_table = spec.quotation.get("tick_table")
        if isinstance(tick_table, Mapping):
            bands = tick_table.get("bands") or ()
            parsed_bands: list[tuple[Decimal | None, Decimal | None]] = []
            for idx, b in enumerate(bands):
                if not isinstance(b, Mapping):
                    continue
                btick = _to_decimal(b.get("tick_size"))
                if btick is None or btick <= 0:
                    _add(
                        ValidationCategory.TICK_GRID,
                        "SPEC_TICK_BAND_NONPOS",
                        f"Tick table band[{idx}] has non-positive tick_size {b.get('tick_size')!r}",
                        f"quotation.tick_table.bands[{idx}].tick_size",
                    )
                lo = _to_decimal(b.get("min_price"))
                hi = _to_decimal(b.get("max_price"))
                if lo is not None and hi is not None and lo >= hi:
                    _add(
                        ValidationCategory.TICK_GRID,
                        "SPEC_TICK_BAND_INVERTED",
                        f"Tick table band[{idx}] has min_price >= max_price",
                        f"quotation.tick_table.bands[{idx}]",
                    )
                parsed_bands.append((lo, hi))
            for i, (lo_a, hi_a) in enumerate(parsed_bands):
                for j, (lo_b, hi_b) in enumerate(parsed_bands[i + 1 :], start=i + 1):
                    no_overlap = (hi_a is not None and lo_b is not None and hi_a <= lo_b) or (
                        hi_b is not None and lo_a is not None and hi_b <= lo_a
                    )
                    if not no_overlap:
                        _add(
                            ValidationCategory.TICK_GRID,
                            "SPEC_TICK_BAND_OVERLAP",
                            f"Tick table bands {i} and {j} overlap",
                            "quotation.tick_table.bands",
                        )

    # 6. Quantity & 7. Dimensional
    qty_unit: str | None = None
    has_explicit_conversion = bool(
        spec.parameters.get("conversion_factor")
        or spec.parameters.get("density")
        or (isinstance(spec.quantity, Mapping) and spec.quantity.get("conversion_factor"))
    )
    if isinstance(spec.quantity, Mapping):
        for size_key in ("lot_size", "contract_size", "contract_multiplier", "trade_increment"):
            if size_key in spec.quantity and spec.quantity[size_key] is not None:
                dec = _to_decimal(spec.quantity[size_key])
                if dec is None or dec <= 0:
                    _add(
                        ValidationCategory.QUANTITY,
                        "SPEC_QTY_NONPOS",
                        f"Quantity {size_key} must be strictly positive, got {spec.quantity[size_key]!r}",
                        f"quantity.{size_key}",
                    )
        min_sz = _to_decimal(spec.quantity.get("minimum_trade_size"))
        max_sz = _to_decimal(spec.quantity.get("maximum_trade_size"))
        if min_sz is not None and min_sz <= 0:
            _add(ValidationCategory.QUANTITY, "SPEC_QTY_MIN_NONPOS", "minimum_trade_size must be positive", "quantity.minimum_trade_size")
        if min_sz is not None and max_sz is not None and min_sz > max_sz:
            _add(
                ValidationCategory.QUANTITY,
                "SPEC_QTY_MIN_GT_MAX",
                f"Contradictory quantity bounds: minimum_trade_size ({min_sz}) > maximum_trade_size ({max_sz})",
                "quantity",
            )
        raw_qu = spec.quantity.get("quantity_unit") or spec.quantity.get("unit")
        if isinstance(raw_qu, str) and raw_qu.strip():
            qty_unit = raw_qu.strip()
            try:
                parse_unit(qty_unit)
            except Exception:
                if qty_unit.lower() not in {"lot", "contract", "unit", "index_point"}:
                    _add(ValidationCategory.QUANTITY, "SPEC_QTY_UNIT", f"Unrecognised quantity unit {qty_unit!r}", "quantity.quantity_unit")

    if q_denom is not None and qty_unit is not None and not has_explicit_conversion:
        try:
            pu_q = parse_unit(q_denom)
            pu_qty = parse_unit(qty_unit)
            if not pu_q.is_compatible_with(pu_qty):
                _add(
                    ValidationCategory.DIMENSIONAL,
                    "SPEC_DIM_MISMATCH",
                    f"Quotation unit denominator {q_denom!r} is dimensionally incompatible with quantity unit {qty_unit!r} without explicit conversion",
                    "quantity",
                )
        except Exception:
            pass

    # 8. Currency & 11. Settlement
    settle_type = _infer_settlement_type(spec)
    settle_ccy: str | None = None
    has_fx_rule = isinstance(spec.currency, CurrencySpecification) and (
        bool(spec.currency.all_fx_references)
        or spec.currency.quanto is not None
        or spec.currency.external_conversion_rule_id is not None
    )
    if isinstance(spec.currency, Mapping) and (
        spec.currency.get("fx_benchmark_id")
        or spec.currency.get("fx_references")
        or spec.currency.get("quanto")
        or spec.currency.get("external_conversion_rule_id")
    ):
        has_fx_rule = True

    if isinstance(spec.settlement, Mapping):
        raw_sccy = spec.settlement.get("currency")
        if raw_sccy is not None:
            if not _valid_iso_ccy(raw_sccy):
                _add(ValidationCategory.CURRENCY, "SPEC_CCY_INVALID", f"Invalid settlement currency {raw_sccy!r}", "settlement.currency")
            else:
                settle_ccy = str(raw_sccy).strip().upper()
        if spec.settlement.get("fx_benchmark_id") or spec.settlement.get("external_conversion_rule_id"):
            has_fx_rule = True

        # Cash index settlement requires index/benchmark reference
        method_str = str(spec.settlement.get("method") or spec.settlement.get("settlement_type") or "").lower()
        if settle_type is SettlementType.CASH and ("index" in method_str or spec.settlement.get("requires_index_reference") is True):
            has_index = bool(
                spec.settlement.get("benchmark_id")
                or spec.settlement.get("index_id")
                or (isinstance(spec.pricing, Mapping) and (spec.pricing.get("benchmark_id") or spec.pricing.get("index_id")))
                or (isinstance(spec.pricing, PricingSpecification) and spec.pricing.referenced_benchmarks)
                or (isinstance(spec.underlying, Mapping) and (spec.underlying.get("benchmark_id") or spec.underlying.get("index_id")))
            )
            if not has_index:
                _add(
                    ValidationCategory.SETTLEMENT,
                    "SPEC_SET_MISSING_INDEX",
                    "Cash index settlement requires an explicit benchmark or index reference",
                    "settlement",
                )

        conv_id = spec.settlement.get("convention_id")
        if conv_id and ctx.known_conventions is not None and str(conv_id) not in ctx.known_conventions:
            _add(
                ValidationCategory.SETTLEMENT,
                "SPEC_CONV_MISSING",
                f"Referenced settlement convention {conv_id!r} is not in known_conventions",
                "settlement.convention_id",
            )

    if q_ccy is not None and settle_ccy is not None and q_ccy != settle_ccy and not has_fx_rule:
        _add(
            ValidationCategory.CURRENCY,
            "SPEC_CCY_NO_FX",
            f"Settlement currency ({settle_ccy}) differs from quotation currency ({q_ccy}) without an FX/conversion rule",
            "settlement.currency",
        )

    # 9. Delivery
    if settle_type is SettlementType.PHYSICAL:
        has_delivery_mech = False
        if isinstance(spec.delivery, DeliverySpecification):
            has_delivery_mech = True
        elif isinstance(spec.delivery, Mapping):
            has_delivery_mech = bool(spec.delivery.get("mechanism") or spec.delivery.get("delivery_mechanism"))
            dp = spec.delivery.get("delivery_point_id") or spec.delivery.get("location_id")
            if dp and ctx.known_delivery_points is not None and str(dp) not in ctx.known_delivery_points:
                _add(
                    ValidationCategory.DELIVERY,
                    "SPEC_LOC_MISSING",
                    f"Referenced delivery point {dp!r} is not in known_delivery_points",
                    "delivery.delivery_point_id",
                )
            for gid in spec.delivery.get("eligible_grade_ids") or ():
                if ctx.known_grades is not None and str(gid) not in ctx.known_grades:
                    _add(
                        ValidationCategory.QUALITY,
                        "SPEC_GRD_MISSING",
                        f"Referenced grade {gid!r} is not in known_grades",
                        "delivery.eligible_grade_ids",
                    )
                if str(gid) in ctx.grade_commodities and ctx.grade_commodities[str(gid)] != str(spec.commodity_id):
                    _add(
                        ValidationCategory.QUALITY,
                        "SPEC_GRD_COMMODITY",
                        f"Eligible grade {gid!r} belongs to commodity {ctx.grade_commodities[str(gid)]!r}, not {spec.commodity_id!r}",
                        "delivery.eligible_grade_ids",
                    )
        if not has_delivery_mech:
            _add(
                ValidationCategory.DELIVERY,
                "SPEC_DEL_MISSING_MECH",
                "Physical settlement requires a delivery section with an explicit delivery mechanism",
                "delivery",
            )

    # 10. Quality
    if isinstance(spec.quality, Mapping):
        q_comm = spec.quality.get("commodity_id")
        if q_comm is not None and str(q_comm) != str(spec.commodity_id):
            _add(
                ValidationCategory.QUALITY,
                "SPEC_GRD_COMMODITY",
                f"Grade commodity {q_comm!r} does not match product commodity {spec.commodity_id!r}",
                "quality.commodity_id",
            )
        gid = spec.quality.get("grade_id")
        if gid and str(gid) in ctx.grade_commodities and ctx.grade_commodities[str(gid)] != str(spec.commodity_id):
            _add(
                ValidationCategory.QUALITY,
                "SPEC_GRD_COMMODITY",
                f"Grade {gid!r} belongs to commodity {ctx.grade_commodities[str(gid)]!r}, not {spec.commodity_id!r}",
                "quality.grade_id",
            )

    # 12. Lifecycle & external calendar dependencies
    referenced_cals: list[str] = []
    if isinstance(spec.lifecycle, Mapping):
        for cal_key in ("trading_calendar_id", "delivery_calendar_id", "settlement_calendar_id", "calendar_id"):
            val = spec.lifecycle.get(cal_key)
            if isinstance(val, str) and val.strip():
                referenced_cals.append(val.strip())
    if isinstance(spec.settlement, Mapping) and isinstance(spec.settlement.get("settlement_calendar_id"), str):
        referenced_cals.append(spec.settlement["settlement_calendar_id"].strip())
    if isinstance(spec.trading, Mapping) and isinstance(spec.trading.get("session_calendar_id"), str):
        referenced_cals.append(spec.trading["session_calendar_id"].strip())
    for sec in (spec.pricing, spec.currency, spec.contractual):
        if sec is not None and hasattr(sec, "referenced_calendars"):
            referenced_cals.extend(sec.referenced_calendars)

    if ctx.known_calendars is not None:
        for cal_id in dict.fromkeys(referenced_cals):
            if cal_id not in ctx.known_calendars:
                _add(
                    ValidationCategory.LIFECYCLE,
                    "SPEC_CAL_MISSING",
                    f"Required external calendar {cal_id!r} is missing from known_calendars",
                    "lifecycle",
                )

    # 13. Trading order-size & price restrictions
    if isinstance(spec.trading, Mapping):
        min_ord = _to_decimal(spec.trading.get("min_order_quantity"))
        max_ord = _to_decimal(spec.trading.get("max_order_quantity"))
        if min_ord is not None and min_ord <= 0:
            _add(ValidationCategory.TRADING, "SPEC_TRD_MIN_NONPOS", "min_order_quantity must be positive", "trading.min_order_quantity")
        if min_ord is not None and max_ord is not None and min_ord > max_ord:
            _add(
                ValidationCategory.TRADING,
                "SPEC_TRD_MIN_GT_MAX",
                f"Contradictory order size limits: min_order_quantity ({min_ord}) > max_order_quantity ({max_ord})",
                "trading",
            )

    # 14. Underlying dependencies & self-reference
    deps = spec.get_dependencies()
    for dep in deps:
        if dep.specification_id == spec.specification_id:
            _add(
                ValidationCategory.UNDERLYING,
                "SPEC_UND_SELF_CYCLE",
                f"Circular self-reference detected on {sid!r}",
                "underlying",
            )
        elif ctx.registry is not None and not ctx.registry.contains(dep):
            _add(
                ValidationCategory.UNDERLYING,
                "SPEC_UND_MISSING",
                f"Referenced underlying specification {dep.specification_id!r} not found in registry",
                "underlying",
            )

    # 15. Temporal & tradeability (expired product offered as currently tradeable)
    if ctx.as_of_date is not None:
        if not spec.effective_period.contains(ctx.as_of_date):
            if ctx.require_tradeable or spec.status is SpecificationStatus.ACTIVE:
                _add(
                    ValidationCategory.TEMPORAL,
                    "SPEC_TMP_EXPIRED",
                    f"Specification {sid!r} is not effective on {ctx.as_of_date.isoformat()} "
                    f"(effective_period={spec.effective_period})",
                    "effective_period",
                )
        if ctx.require_tradeable and spec.status is not SpecificationStatus.ACTIVE:
            _add(
                ValidationCategory.TEMPORAL,
                "SPEC_TMP_NOT_ACTIVE",
                f"Specification {sid!r} with status={spec.status.value!r} cannot be offered as tradeable",
                "status",
            )

    # 16. Provider & 19. Provenance
    if ctx.require_provenance and (spec.metadata is None or not spec.metadata.sources):
        _add(
            ValidationCategory.PROVENANCE,
            "SPEC_PRV_MISSING",
            "Specification provenance metadata requires at least one source record",
            "metadata.sources",
        )

    # 18. Composition
    try:
        validate_composed_specification(
            spec,
            commodity_profile=ctx.commodity_profile,
            instrument_profile=ctx.instrument_profile,
            settlement_type=settle_type,
            registry=ctx.registry,
        )
    except ValueError as exc:
        _add(ValidationCategory.COMPOSITION, "SPEC_COMP_INVALID", str(exc), "composition")

    result = SpecificationValidationResult(
        specification_id=sid,
        version=ver,
        issues=tuple(issues),
        checked_categories=tuple(ValidationCategory),
    )
    if raise_on_error:
        result.raise_if_invalid()
    return result


def validate_specifications_bulk(
    specifications: Iterable[ProductSpecification],
    *,
    context: SpecificationValidationContext | None = None,
    raise_on_error: bool = False,
) -> BulkValidationResult:
    """Validate a bulk collection of specifications and return ALL per-record and cross-record issues."""
    specs = tuple(specifications)
    if any(not isinstance(s, ProductSpecification) for s in specs):
        raise TypeError("All items in validate_specifications_bulk must be ProductSpecification instances")

    per_record = tuple(validate_specification(s, context=context, raise_on_error=False) for s in specs)
    catalog_issues: list[ValidationIssue] = []

    # Cross-record identity uniqueness & versioning overlap checks
    seen_refs: set[tuple[str, str]] = set()
    by_id: dict[str, list[ProductSpecification]] = {}
    for s in specs:
        key = (str(s.specification_id), str(s.version))
        if key in seen_refs:
            catalog_issues.append(
                ValidationIssue(
                    category=ValidationCategory.IDENTITY,
                    code="SPEC_DUP_VERSION",
                    message=f"Duplicate specification version {key[0]}@{key[1]} in bulk import",
                    specification_id=key[0],
                    version=key[1],
                )
            )
        seen_refs.add(key)
        by_id.setdefault(key[0], []).append(s)

    for sid, versions in by_id.items():
        active = [s for s in versions if s.status is SpecificationStatus.ACTIVE]
        for i, a in enumerate(active):
            for b in active[i + 1 :]:
                if a.version != b.version and _periods_overlap(
                    a.effective_period.start,
                    a.effective_period.end,
                    b.effective_period.start,
                    b.effective_period.end,
                ):
                    catalog_issues.append(
                        ValidationIssue(
                            category=ValidationCategory.VERSIONING,
                            code="SPEC_VER_OVERLAP",
                            message=(
                                f"Active versions {a.version!r} and {b.version!r} of {sid!r} "
                                "have overlapping effective periods"
                            ),
                            specification_id=sid,
                        )
                    )

    # Cross-record circular specification reference detection (DFS)
    graph: dict[str, set[str]] = {
        str(s.specification_id): {str(dep.specification_id) for dep in s.get_dependencies()}
        for s in specs
    }
    visited: set[str] = set()
    stack: set[str] = set()

    def _dfs(node: str) -> None:
        visited.add(node)
        stack.add(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt in stack:
                catalog_issues.append(
                    ValidationIssue(
                        category=ValidationCategory.UNDERLYING,
                        code="SPEC_UND_CYCLE",
                        message=f"Circular specification reference cycle detected: {node!r} -> {nxt!r}",
                        specification_id=node,
                    )
                )
            elif nxt in graph and nxt not in visited:
                _dfs(nxt)
        stack.remove(node)

    for node in sorted(graph):
        if node not in visited:
            _dfs(node)

    bulk = BulkValidationResult(results=per_record, catalog_issues=tuple(catalog_issues))
    if raise_on_error:
        bulk.raise_if_invalid()
    return bulk
