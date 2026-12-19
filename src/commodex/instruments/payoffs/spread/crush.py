"""Oilseed crush spread payoff: meal + oil processing revenues minus oilseed feedstock cost (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .normalisation import LegNormalisationSpec
from .processing import ProcessingInputLeg, ProcessingOutputLeg, ProcessingSpreadPayoff

__all__ = ("CrushSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class CrushSpreadPayoff(ProcessingSpreadPayoff):
    """Oilseed processing margin (soybean/canola/sunflower crush) with explicit contractual yield ratios."""

    @classmethod
    def oilseed_crush(
        cls,
        *,
        payoff_id: str,
        meal_price_key: str,
        oil_price_key: str,
        seed_price_key: str,
        meal_yield: Decimal,
        oil_yield: Decimal,
        seed_input: Decimal = Decimal("1"),
        currency: str,
        meal_normalisation: LegNormalisationSpec | None = None,
        oil_normalisation: LegNormalisationSpec | None = None,
        seed_normalisation: LegNormalisationSpec | None = None,
        **kwargs,
    ) -> CrushSpreadPayoff:
        """Build ``meal_yield * P_meal + oil_yield * P_oil - seed_input * P_seed - C``."""
        return cls(
            payoff_id=payoff_id,
            currency=currency,
            outputs=(
                ProcessingOutputLeg(
                    leg_id="meal",
                    price_key=_text(meal_price_key, "meal_price_key"),
                    yield_ratio=_exact_decimal(meal_yield, "meal_yield"),
                    normalisation=meal_normalisation,
                ),
                ProcessingOutputLeg(
                    leg_id="oil",
                    price_key=_text(oil_price_key, "oil_price_key"),
                    yield_ratio=_exact_decimal(oil_yield, "oil_yield"),
                    normalisation=oil_normalisation,
                ),
            ),
            inputs=(
                ProcessingInputLeg(
                    leg_id="oilseed",
                    price_key=_text(seed_price_key, "seed_price_key"),
                    input_ratio=_exact_decimal(seed_input, "seed_input"),
                    normalisation=seed_normalisation,
                ),
            ),
            **kwargs,
        )
