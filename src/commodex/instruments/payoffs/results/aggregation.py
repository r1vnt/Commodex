"""Strict compatibility-checked result aggregation rejecting mismatched currencies, units, and categories (Section 33.4).

Enforces Section 33.4:
- USD 100,000 + EUR 50,000 + delivery of 10,000 MWh remain THREE separate buckets when grouped,
  and direct aggregation WITHOUT explicit authorised FX conversion raises :class:`IncompatibleAggregationError`.
- Realised results and simulated/scenario results cannot be silently aggregated together.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from ..linear.base import _normalize_ccy
from ..primitives.types import _exact_decimal
from .base import PayoffResult
from .monetary import MonetaryResultComponent
from .physical import PhysicalResultComponent
from .quantity import QuantityResultComponent
from .scalar import ScalarResultComponent
from .types import PayoffComponentResult

__all__ = (
    "IncompatibleAggregationError",
    "AggregatedComponentSummary",
    "aggregate_monetary_components",
    "aggregate_quantity_components",
    "group_compatible_components",
    "aggregate_payoff_results",
)


class IncompatibleAggregationError(ValueError):
    """Raised when attempting to combine components with incompatible categories, currencies, units, or modes."""


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregatedComponentSummary:
    """Lossless partition of heterogeneous components into separately totalled compatible buckets."""

    monetary_totals: tuple[MonetaryResultComponent, ...]
    physical_totals: tuple[PhysicalResultComponent, ...]
    quantity_totals: tuple[QuantityResultComponent, ...]
    scalar_totals: tuple[ScalarResultComponent, ...]
    unaggregated_components: tuple[PayoffComponentResult, ...]

    @property
    def total_bucket_count(self) -> int:
        return (
            len(self.monetary_totals)
            + len(self.physical_totals)
            + len(self.quantity_totals)
            + len(self.scalar_totals)
            + len(self.unaggregated_components)
        )


def aggregate_monetary_components(
    components: Sequence[PayoffComponentResult],
    *,
    target_currency: str | None = None,
    fx_rates: Mapping[str, Decimal] | None = None,
    component_id: str = "aggregated_monetary",
) -> MonetaryResultComponent:
    """Aggregate monetary components; rejects non-monetary or unconvertible currencies."""
    if not components:
        raise ValueError("Cannot aggregate an empty component sequence")
    for c in components:
        if not isinstance(c, MonetaryResultComponent):
            raise IncompatibleAggregationError(
                f"Cannot aggregate non-monetary component {c.component_id!r} (category={c.category.value}) into monetary total"
            )

    currencies = tuple(dict.fromkeys(c.currency for c in components))
    tgt = _normalize_ccy(target_currency, "target_currency") if target_currency is not None else currencies[0]
    if len(currencies) > 1 and (target_currency is None or fx_rates is None):
        raise IncompatibleAggregationError(
            f"Incompatible currencies {currencies} require explicit target_currency and authorised fx_rates"
        )

    total = Decimal("0")
    for c in components:
        assert isinstance(c, MonetaryResultComponent)
        if c.currency == tgt:
            total += c.amount
        else:
            assert fx_rates is not None
            pair = f"{c.currency}/{tgt}"
            inv_pair = f"{tgt}/{c.currency}"
            if pair in fx_rates:
                rate = _exact_decimal(fx_rates[pair], pair)
                if rate <= Decimal("0"):
                    raise ValueError(f"FX rate {pair} must be > 0")
                total += c.amount * rate
            elif inv_pair in fx_rates:
                inv = _exact_decimal(fx_rates[inv_pair], inv_pair)
                if inv <= Decimal("0"):
                    raise ValueError(f"FX rate {inv_pair} must be > 0")
                total += c.amount / inv
            else:
                raise IncompatibleAggregationError(
                    f"Missing authorised FX conversion rate for {pair} (or {inv_pair})"
                )

    return MonetaryResultComponent(
        component_id=component_id,
        amount=total,
        currency=tgt,
    )


def aggregate_quantity_components(
    components: Sequence[PayoffComponentResult],
    *,
    component_id: str = "aggregated_quantity",
) -> QuantityResultComponent:
    """Aggregate compatible quantity/physical components sharing identical units; rejects unit mismatches."""
    if not components:
        raise ValueError("Cannot aggregate an empty component sequence")
    units: set[str] = set()
    total = Decimal("0")
    for c in components:
        if isinstance(c, (QuantityResultComponent, PhysicalResultComponent)):
            units.add(c.unit)
            total += c.quantity
        else:
            raise IncompatibleAggregationError(
                f"Cannot aggregate component {c.component_id!r} (category={c.category.value}) as a quantity"
            )
    if len(units) > 1:
        raise IncompatibleAggregationError(f"Incompatible quantity units cannot be summed: {sorted(units)}")
    unit = next(iter(units))
    return QuantityResultComponent(component_id=component_id, quantity=total, unit=unit)


def group_compatible_components(components: Sequence[PayoffComponentResult]) -> AggregatedComponentSummary:
    """Group heterogeneous components without forcing unauthorised FX or cross-unit conversions.

    Example: ``USD 100,000 + EUR 50,000 + 10,000 MWh`` yields 3 distinct buckets:
    ``USD 100,000``, ``EUR 50,000``, and ``10,000 MWh``.
    """
    mon_by_ccy: dict[str, Decimal] = {}
    phys_by_key: dict[tuple[str, str, str], Decimal] = {}
    qty_by_unit: dict[str, Decimal] = {}
    scalar_by_unit: dict[str | None, Decimal] = {}
    other: list[PayoffComponentResult] = []

    for c in components:
        if isinstance(c, MonetaryResultComponent):
            mon_by_ccy[c.currency] = mon_by_ccy.get(c.currency, Decimal("0")) + c.amount
        elif isinstance(c, PhysicalResultComponent):
            key = (c.commodity_reference, c.unit, c.direction.value)
            phys_by_key[key] = phys_by_key.get(key, Decimal("0")) + c.quantity
        elif isinstance(c, QuantityResultComponent):
            qty_by_unit[c.unit] = qty_by_unit.get(c.unit, Decimal("0")) + c.quantity
        elif isinstance(c, ScalarResultComponent):
            scalar_by_unit[c.unit] = scalar_by_unit.get(c.unit, Decimal("0")) + c.value
        else:
            other.append(c)

    return AggregatedComponentSummary(
        monetary_totals=tuple(
            MonetaryResultComponent(component_id=f"monetary:{ccy}", amount=amt, currency=ccy)
            for ccy, amt in mon_by_ccy.items()
        ),
        physical_totals=tuple(
            PhysicalResultComponent(
                component_id=f"physical:{comm}:{unit}:{direction}",
                commodity_reference=comm,
                quantity=qty,
                unit=unit,
                direction=direction,  # type: ignore[arg-type]
            )
            for (comm, unit, direction), qty in phys_by_key.items()
        ),
        quantity_totals=tuple(
            QuantityResultComponent(component_id=f"quantity:{unit}", quantity=qty, unit=unit)
            for unit, qty in qty_by_unit.items()
        ),
        scalar_totals=tuple(
            ScalarResultComponent(component_id=f"scalar:{unit or 'dimensionless'}", value=val, unit=unit)
            for unit, val in scalar_by_unit.items()
        ),
        unaggregated_components=tuple(other),
    )


def aggregate_payoff_results(
    results: Sequence[PayoffResult],
    *,
    allow_mixed_modes: bool = False,
) -> AggregatedComponentSummary:
    """Aggregate multiple :class:`PayoffResult` objects into compatible buckets, rejecting realised/simulated mixing."""
    if not results:
        raise ValueError("Cannot aggregate an empty sequence of PayoffResult")
    modes = {r.evaluation_mode for r in results}
    if not allow_mixed_modes and len(modes) > 1:
        raise IncompatibleAggregationError(
            f"Cannot aggregate PayoffResults across mixed evaluation modes: {sorted(m.value for m in modes)}"
        )
    all_comps: list[PayoffComponentResult] = []
    for r in results:
        if not r.is_complete:
            raise IncompatibleAggregationError(
                f"Cannot aggregate incomplete PayoffResult {r.payoff_reference.payoff_id!r} "
                f"(status={r.evaluation_status.value})"
            )
        all_comps.extend(r.components)
    return group_compatible_components(all_comps)
