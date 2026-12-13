"""Unified immutable contractual pricing specification for commodity instruments.

Declares the contractual inputs, references, periods, and pricing conventions used
to construct an instrument's price. Does not calculate fair value.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ....core.calendar.provenance import freeze_audit_value
from ..identifiers import _text
from .averaging import AveragePriceSpecification
from .differential import DifferentialPriceSpecification
from .enums import PricingMethod, PricingSpecificationScope
from .escalation import EscalationSpecification
from .fallback import PricingFallbackSpecification
from .fixed import FixedPriceSpecification
from .floating import FloatingPriceSpecification
from .formula import CustomPriceSpecification, FormulaPriceSpecification
from .index_linked import IndexLinkedPriceSpecification
from .price_optionalities import PriceOptionalitySpecification, TieredPriceSpecification
from .pricing_period import PricingPeriodSpecification
from .provisional import ProvisionalPriceSpecification
from .validation import validate_pricing_specification

__all__ = [
    "PricingSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True, kw_only=True)
class PricingSpecification:
    """Declarative contractual pricing specification for a product or trade instance."""

    pricing_method: PricingMethod | str
    currency: str | None = None
    quotation_unit: str | None = None
    scope: PricingSpecificationScope | str = PricingSpecificationScope.PRODUCT
    fixed: FixedPriceSpecification | None = None
    floating: FloatingPriceSpecification | None = None
    average: AveragePriceSpecification | None = None
    differential: DifferentialPriceSpecification | None = None
    formula: FormulaPriceSpecification | None = None
    index_linked: IndexLinkedPriceSpecification | None = None
    tiered: TieredPriceSpecification | None = None
    escalation: EscalationSpecification | None = None
    provisional: ProvisionalPriceSpecification | None = None
    optionality: PriceOptionalitySpecification | None = None
    custom: CustomPriceSpecification | None = None
    pricing_period: PricingPeriodSpecification | None = None
    fallback: PricingFallbackSpecification | None = None
    rounding_decimals: int | None = None
    allow_negative_prices: bool = True
    convention_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "pricing_method", PricingMethod(self.pricing_method))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        object.__setattr__(self, "quotation_unit", _opt_text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "scope", PricingSpecificationScope(self.scope))
        if type(self.allow_negative_prices) is not bool:
            raise TypeError("allow_negative_prices must be bool")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
        if not isinstance(self.metadata, Mapping):
            raise TypeError("metadata must be a Mapping")
        object.__setattr__(self, "metadata", cast(Mapping[str, object], freeze_audit_value(self.metadata)))
        self.validate()

    def validate(self) -> None:
        validate_pricing_specification(self)

    @property
    def referenced_benchmarks(self) -> tuple[str, ...]:
        """Collect all external benchmark/index identifiers referenced by this specification."""
        refs: list[str] = []
        if self.floating is not None:
            refs.append(self.floating.benchmark_id)
        if self.average is not None:
            refs.append(self.average.benchmark_id)
        if self.differential is not None:
            refs.append(self.differential.benchmark_id)
            for adj in self.differential.adjustments:
                if adj.reference_id is not None:
                    refs.append(adj.reference_id)
        if self.formula is not None:
            for inp in self.formula.required_inputs:
                if inp.reference_id is not None:
                    refs.append(inp.reference_id)
        if self.index_linked is not None:
            refs.append(self.index_linked.index_id)
        if self.tiered is not None:
            for tier in self.tiered.tiers:
                if tier.benchmark_id is not None:
                    refs.append(tier.benchmark_id)
        if self.escalation is not None and self.escalation.reference_index_id is not None:
            refs.append(self.escalation.reference_index_id)
        if self.provisional is not None:
            refs.append(self.provisional.preliminary_reference_id)
            refs.append(self.provisional.final_reference_id)
        if self.custom is not None:
            refs.extend(self.custom.required_references)
        if self.fallback is not None:
            for step in self.fallback.steps:
                if step.substitute_benchmark_id is not None:
                    refs.append(step.substitute_benchmark_id)
        return tuple(dict.fromkeys(refs))

    @property
    def referenced_calendars(self) -> tuple[str, ...]:
        """Collect all Calendar identifiers declared across pricing periods and rules."""
        cals: list[str] = []
        for period in (
            self.pricing_period,
            self.floating.fixing_period if self.floating else None,
            self.average.observation_schedule if self.average else None,
            self.differential.pricing_period if self.differential else None,
            self.index_linked.pricing_period if self.index_linked else None,
            self.provisional.preliminary_pricing_period if self.provisional else None,
            self.provisional.final_pricing_period if self.provisional else None,
        ):
            if period is not None and period.calendar_id is not None:
                cals.append(period.calendar_id)
        if self.floating is not None and self.floating.publication_calendar_id is not None:
            cals.append(self.floating.publication_calendar_id)
        if self.formula is not None:
            for inp in self.formula.required_inputs:
                if inp.pricing_period is not None and inp.pricing_period.calendar_id is not None:
                    cals.append(inp.pricing_period.calendar_id)
        if self.provisional is not None and self.provisional.true_up_calendar_id is not None:
            cals.append(self.provisional.true_up_calendar_id)
        if self.fallback is not None and self.fallback.fallback_calendar_id is not None:
            cals.append(self.fallback.fallback_calendar_id)
        return tuple(dict.fromkeys(cals))
