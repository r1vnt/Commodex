"""Contractual leg ratios and ratio-spread derivation helpers (Section 11)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from ....core.conventions.quotation.enums import SpreadQuotationMode
from ....core.conventions.quotation.spreads import SpreadQuotationConvention
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin
from .types import (
    SpreadCategory,
    SpreadLegObservation,
    SpreadObservation,
    SpreadOriginKind,
    SpreadProvenance,
    TimingSynchronisationPolicy,
)

__all__ = (
    "SpreadLegRatio",
    "ratio_summary_from_convention",
    "compute_price_ratio",
)


def _pos_dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite() or dec <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return dec


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadLegRatio:
    """Contractual leg ratio and directional sign for multi-leg spreads."""

    leg_id: str
    sign: Literal[1, -1]
    ratio: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        if type(self.sign) is not int or self.sign not in (1, -1):
            raise ValueError("sign must be +1 or -1")
        object.__setattr__(self, "ratio", _pos_dec(self.ratio, "ratio"))


def ratio_summary_from_convention(convention: SpreadQuotationConvention) -> tuple[SpreadLegRatio, ...]:
    """Extract canonical :class:`SpreadLegRatio` entries from a Core :class:`SpreadQuotationConvention`."""
    if not isinstance(convention, SpreadQuotationConvention):
        raise TypeError("convention must be a SpreadQuotationConvention")
    return tuple(
        SpreadLegRatio(leg_id=leg_id, sign=sign, ratio=ratio)
        for leg_id, sign, ratio in convention.leg_ratio_summary
    )


def compute_price_ratio(
    numerator: SpreadLegObservation,
    denominator: SpreadLegObservation,
    *,
    spread_id: str,
    fx_rate_denominator_to_numerator: Decimal | None = None,
    unit_factor_denominator_to_numerator: Decimal | None = None,
    sync_policy: TimingSynchronisationPolicy | None = None,
    convention_id: str | None = None,
    metadata: Mapping[str, object] | None = None,
) -> SpreadObservation:
    """Compute a dimensionless price ratio ``R = P_num / P_den`` with currency/unit/timing guards."""
    from .derived import check_leg_synchronisation

    if not isinstance(numerator, SpreadLegObservation) or not isinstance(denominator, SpreadLegObservation):
        raise TypeError("numerator and denominator must be SpreadLegObservation instances")

    mismatch = check_leg_synchronisation((numerator, denominator), sync_policy)

    den_price = denominator.price
    fx_applied: dict[str, Decimal] = {}
    unit_applied: dict[str, Decimal] = {}

    if denominator.currency != numerator.currency:
        if fx_rate_denominator_to_numerator is None:
            raise ValueError(
                f"Currency mismatch ({numerator.currency} vs {denominator.currency}): "
                "supply fx_rate_denominator_to_numerator"
            )
        fx = _pos_dec(fx_rate_denominator_to_numerator, "fx_rate_denominator_to_numerator")
        den_price = den_price * fx
        fx_applied[f"{denominator.currency}->{numerator.currency}"] = fx

    if denominator.quotation_unit.lower() != numerator.quotation_unit.lower():
        if unit_factor_denominator_to_numerator is None:
            raise ValueError(
                f"Unit mismatch ({numerator.quotation_unit} vs {denominator.quotation_unit}): "
                "supply unit_factor_denominator_to_numerator"
            )
        uf = _pos_dec(unit_factor_denominator_to_numerator, "unit_factor_denominator_to_numerator")
        den_price = den_price * uf
        unit_applied[f"{denominator.quotation_unit}->{numerator.quotation_unit}"] = uf

    if den_price == Decimal("0"):
        raise ValueError("Denominator leg price is zero; cannot compute price ratio")

    ratio_val = (numerator.price * numerator.ratio) / (den_price * denominator.ratio)
    ts = max((t for t in (numerator.effective_timestamp, denominator.effective_timestamp) if t is not None), default=None)

    return SpreadObservation(
        spread_id=spread_id,
        category=SpreadCategory.RATIO,
        value=ratio_val,
        currency=numerator.currency,
        quotation_unit="ratio",
        reference_date=max(numerator.reference_date, denominator.reference_date),
        quotation_mode=SpreadQuotationMode.RATIO,
        origin=ObservationOrigin.CALCULATED,
        origin_kind=SpreadOriginKind.DERIVED_FROM_LEGS,
        observed_at=ts,
        legs=(numerator, denominator),
        provenance=SpreadProvenance(
            origin_kind=SpreadOriginKind.DERIVED_FROM_LEGS,
            convention_id=convention_id,
            leg_observable_ids=(numerator.observable_id, denominator.observable_id),
            timing_mismatch=mismatch,
            fx_rates_applied=fx_applied,
            unit_factors_applied=unit_applied,
        ),
        metadata=metadata if metadata is not None else {},
    )
