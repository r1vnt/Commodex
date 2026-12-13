"""Laboratory assay records and splitting-limit / umpire assay resolution."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import AssayStage
from .measurement_basis import QualityMeasurementBasisRule
from .tolerances import SplittingLimitRule

__all__ = [
    "AssayRecord",
    "AssayResolutionResult",
    "resolve_splitting_limit_assay",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class AssayRecord:
    """Laboratory assay certificate with measured quality attributes."""

    assay_id: str
    stage: AssayStage | str
    measurements: Mapping[str, Decimal]
    laboratory: str | None = None
    sample_date: date | None = None
    basis: QualityMeasurementBasisRule | None = None
    certificate_reference: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "assay_id", _text(self.assay_id, "assay_id"))
        object.__setattr__(self, "stage", AssayStage(self.stage))
        if not isinstance(self.measurements, Mapping) or not self.measurements:
            raise ValueError("measurements must be a non-empty mapping of attribute_id to Decimal")
        cleaned: dict[str, Decimal] = {}
        for k, v in self.measurements.items():
            cleaned[_text(k, "attribute_id")] = _decimal(v, f"measurements[{k!r}]")
        object.__setattr__(self, "measurements", MappingProxyType(cleaned))
        object.__setattr__(self, "laboratory", _opt_text(self.laboratory, "laboratory"))
        if self.sample_date is not None:
            _exact_date(self.sample_date, "sample_date")
        if self.basis is not None and not isinstance(self.basis, QualityMeasurementBasisRule):
            raise TypeError("basis must be a QualityMeasurementBasisRule")
        object.__setattr__(
            self,
            "certificate_reference",
            _opt_text(self.certificate_reference, "certificate_reference"),
        )
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class AssayResolutionResult:
    """Resolved final assay values after applying contractual splitting-limit rules."""

    resolved_measurements: Mapping[str, Decimal]
    umpire_invoked_attributes: tuple[str, ...]
    seller_assay_id: str
    buyer_assay_id: str
    umpire_assay_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "resolved_measurements", MappingProxyType(dict(self.resolved_measurements))
        )


def resolve_splitting_limit_assay(
    seller_assay: AssayRecord,
    buyer_assay: AssayRecord,
    splitting_limits: Iterable[SplittingLimitRule],
    *,
    umpire_assay: AssayRecord | None = None,
) -> AssayResolutionResult:
    """Resolve buyer and seller assays using contractual splitting limits and optional umpire assay.

    When ``|seller - buyer| <= splitting_limit``, resolves to the exact mean
    ``(seller + buyer) / 2``. When exceeded, requires ``umpire_assay`` and
    applies the rule's ``umpire_rule`` (``'middle_of_three'``,
    ``'umpire_binding'``, or ``'mean_with_closest'``).
    """
    if not isinstance(seller_assay, AssayRecord) or not isinstance(buyer_assay, AssayRecord):
        raise TypeError("seller_assay and buyer_assay must be AssayRecord instances")
    if umpire_assay is not None and not isinstance(umpire_assay, AssayRecord):
        raise TypeError("umpire_assay must be an AssayRecord")

    rules = tuple(splitting_limits)
    if not rules:
        raise ValueError("At least one SplittingLimitRule is required")
    if not all(isinstance(r, SplittingLimitRule) for r in rules):
        raise TypeError("splitting_limits must contain SplittingLimitRule instances")

    resolved: dict[str, Decimal] = {}
    umpire_attrs: list[str] = []

    for rule in rules:
        attr = rule.attribute_id
        if attr not in seller_assay.measurements or attr not in buyer_assay.measurements:
            raise ValueError(f"Attribute {attr!r} missing from seller or buyer assay")
        s_val = seller_assay.measurements[attr]
        b_val = buyer_assay.measurements[attr]
        if abs(s_val - b_val) <= rule.splitting_limit:
            mean = (Fraction(s_val) + Fraction(b_val)) / 2
            resolved[attr] = Decimal(mean.numerator) / Decimal(mean.denominator)
        else:
            if umpire_assay is None or attr not in umpire_assay.measurements:
                raise ValueError(
                    f"Assay difference for {attr!r} ({abs(s_val - b_val)}) exceeds splitting "
                    f"limit {rule.splitting_limit}; umpire assay is required"
                )
            u_val = umpire_assay.measurements[attr]
            umpire_attrs.append(attr)
            if rule.umpire_rule == "umpire_binding":
                resolved[attr] = u_val
            elif rule.umpire_rule == "middle_of_three":
                resolved[attr] = sorted((s_val, b_val, u_val))[1]
            elif rule.umpire_rule == "mean_with_closest":
                closest = s_val if abs(s_val - u_val) <= abs(b_val - u_val) else b_val
                mean = (Fraction(u_val) + Fraction(closest)) / 2
                resolved[attr] = Decimal(mean.numerator) / Decimal(mean.denominator)
            else:
                raise ValueError(f"Unsupported umpire_rule {rule.umpire_rule!r}")

    return AssayResolutionResult(
        resolved_measurements=resolved,
        umpire_invoked_attributes=tuple(umpire_attrs),
        seller_assay_id=seller_assay.assay_id,
        buyer_assay_id=buyer_assay.assay_id,
        umpire_assay_id=umpire_assay.assay_id if umpire_assay is not None else None,
    )
