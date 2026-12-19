"""Approved substitute, estimate, and synthetic scenario resolution preserving epistemological distinctions (Section 39.1 & 39.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from .types import (
    DataSlot,
    MissingDataStrategy,
    ResolvedDataPoint,
    ValueResolutionCategory,
    _exact_decimal_opt,
    _normalize_currency,
    _observed_point,
    _opt_text,
)

__all__ = (
    "SubstituteValue",
    "apply_substitution",
    "apply_estimate",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SubstituteValue:
    """Externally supplied approved substitute, estimate, or synthetic scenario value for a slot."""

    substitute_id: str
    substitute_observable_reference: str
    value: Decimal
    unit: str | None = None
    currency: str | None = None
    resolution_category: ValueResolutionCategory | str = ValueResolutionCategory.CONTRACTUAL_FALLBACK
    reason: str = "Approved contractual substitute"

    def __post_init__(self) -> None:
        object.__setattr__(self, "substitute_id", _text(self.substitute_id, "substitute_id"))
        object.__setattr__(
            self,
            "substitute_observable_reference",
            _text(self.substitute_observable_reference, "substitute_observable_reference"),
        )
        val = _exact_decimal_opt(self.value, "value")
        if val is None:
            raise ValueError("SubstituteValue.value cannot be None")
        object.__setattr__(self, "value", val)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        cat = (
            self.resolution_category
            if isinstance(self.resolution_category, ValueResolutionCategory)
            else ValueResolutionCategory(str(self.resolution_category))
        )
        if cat is ValueResolutionCategory.OBSERVED_ORIGINAL:
            raise ValueError(
                "SubstituteValue cannot claim ValueResolutionCategory.OBSERVED_ORIGINAL"
            )
        object.__setattr__(self, "resolution_category", cat)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))


def apply_substitution(
    slots: Sequence[DataSlot],
    *,
    substitutes: Mapping[str, SubstituteValue],
) -> tuple[ResolvedDataPoint, ...]:
    """Substitute missing slots using approved alternative references while preserving ``resolution_category``."""
    out: list[ResolvedDataPoint] = []
    for s in slots:
        if not s.is_missing:
            out.append(_observed_point(s))
            continue
        sub = substitutes.get(s.slot_id)
        if sub is None:
            out.append(
                ResolvedDataPoint(
                    slot_id=s.slot_id,
                    observable_reference=s.observable_reference,
                    timestamp=s.timestamp,
                    value=None,
                    unit=s.unit,
                    currency=s.currency,
                    resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                    strategy_applied=MissingDataStrategy.SUBSTITUTE,
                    reason="No approved substitute supplied for missing slot",
                    metadata=s.metadata,
                )
            )
            continue

        if s.unit is not None and sub.unit is not None and s.unit != sub.unit:
            raise ValueError(f"Substitute unit {sub.unit!r} does not match required unit {s.unit!r}")
        if s.currency is not None and sub.currency is not None and s.currency != sub.currency:
            raise ValueError(f"Substitute currency {sub.currency!r} does not match required currency {s.currency!r}")

        meta = dict(s.metadata)
        meta["substitute_observable_reference"] = sub.substitute_observable_reference
        out.append(
            ResolvedDataPoint(
                slot_id=s.slot_id,
                observable_reference=s.observable_reference,
                timestamp=s.timestamp,
                value=sub.value,
                unit=sub.unit or s.unit,
                currency=sub.currency or s.currency,
                resolution_category=sub.resolution_category,
                strategy_applied=MissingDataStrategy.SUBSTITUTE,
                source_slot_ids=(sub.substitute_id,),
                is_imputed=sub.resolution_category is ValueResolutionCategory.ANALYTICAL_IMPUTATION,
                introduces_lookahead_bias=False,
                reason=sub.reason,
                metadata=meta,
            )
        )
    return tuple(out)


def apply_estimate(
    slots: Sequence[DataSlot],
    *,
    estimates: Mapping[str, SubstituteValue],
) -> tuple[ResolvedDataPoint, ...]:
    """Resolve missing slots using externally supplied model projections or synthetic scenarios."""
    out: list[ResolvedDataPoint] = []
    for s in slots:
        if not s.is_missing:
            out.append(_observed_point(s))
            continue
        est = estimates.get(s.slot_id)
        if est is None:
            out.append(
                ResolvedDataPoint(
                    slot_id=s.slot_id,
                    observable_reference=s.observable_reference,
                    timestamp=s.timestamp,
                    value=None,
                    unit=s.unit,
                    currency=s.currency,
                    resolution_category=ValueResolutionCategory.UNRESOLVED_MISSING,
                    strategy_applied=MissingDataStrategy.ESTIMATE,
                    reason="No authorised external estimate supplied",
                    metadata=s.metadata,
                )
            )
            continue

        cat = (
            est.resolution_category
            if est.resolution_category
            in (ValueResolutionCategory.MODEL_PROJECTION, ValueResolutionCategory.SYNTHETIC_SCENARIO)
            else ValueResolutionCategory.MODEL_PROJECTION
        )
        out.append(
            ResolvedDataPoint(
                slot_id=s.slot_id,
                observable_reference=s.observable_reference,
                timestamp=s.timestamp,
                value=est.value,
                unit=est.unit or s.unit,
                currency=est.currency or s.currency,
                resolution_category=cat,
                strategy_applied=MissingDataStrategy.ESTIMATE,
                source_slot_ids=(est.substitute_id,),
                is_imputed=True,
                introduces_lookahead_bias=False,
                reason=est.reason,
                metadata=s.metadata,
            )
        )
    return tuple(out)
