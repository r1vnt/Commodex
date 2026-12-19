"""Crack spread payoff: refined-product revenue minus crude input cost with explicit contractual yields (Section 13.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import BaseSpreadPayoff, SpreadLegSpec
from .normalisation import LegNormalisationSpec
from .processing import ProcessingInputLeg, ProcessingOutputLeg, ProcessingSpreadPayoff

__all__ = ("CrackSpreadPayoff",)


@dataclass(frozen=True, kw_only=True)
class CrackSpreadPayoff(ProcessingSpreadPayoff):
    """Refined-product crack spread built on :class:`ProcessingSpreadPayoff` (e.g. 1:1 or 3:2:1 crack).

    All product yields and crude input ratios must be supplied explicitly by contract terms.
    """

    @classmethod
    def single_product(
        cls,
        *,
        payoff_id: str,
        product_price_key: str,
        crude_price_key: str,
        currency: str,
        product_yield: Decimal = Decimal("1"),
        crude_input: Decimal = Decimal("1"),
        product_normalisation: LegNormalisationSpec | None = None,
        crude_normalisation: LegNormalisationSpec | None = None,
        **kwargs,
    ) -> CrackSpreadPayoff:
        """Build a 1-product crack spread ``product_yield * P_product - crude_input * P_crude - C``."""
        return cls(
            payoff_id=payoff_id,
            currency=currency,
            outputs=(
                ProcessingOutputLeg(
                    leg_id="refined_product",
                    price_key=_text(product_price_key, "product_price_key"),
                    yield_ratio=_exact_decimal(product_yield, "product_yield"),
                    normalisation=product_normalisation,
                ),
            ),
            inputs=(
                ProcessingInputLeg(
                    leg_id="crude_oil",
                    price_key=_text(crude_price_key, "crude_price_key"),
                    input_ratio=_exact_decimal(crude_input, "crude_input"),
                    normalisation=crude_normalisation,
                ),
            ),
            **kwargs,
        )

    @classmethod
    def three_two_one(
        cls,
        *,
        payoff_id: str,
        gasoline_price_key: str,
        distillate_price_key: str,
        crude_price_key: str,
        currency: str,
        gasoline_ratio: Decimal,
        distillate_ratio: Decimal,
        crude_ratio: Decimal,
        gasoline_normalisation: LegNormalisationSpec | None = None,
        distillate_normalisation: LegNormalisationSpec | None = None,
        crude_normalisation: LegNormalisationSpec | None = None,
        **kwargs,
    ) -> CrackSpreadPayoff:
        """Build a per-barrel multi-product crack ``(r_gas * P_gas + r_dist * P_dist - r_crude * P_crude) / r_crude``."""
        cr = _exact_decimal(crude_ratio, "crude_ratio")
        if cr <= Decimal("0"):
            raise ValueError("crude_ratio must be > 0")
        gr = _exact_decimal(gasoline_ratio, "gasoline_ratio")
        dr = _exact_decimal(distillate_ratio, "distillate_ratio")
        return cls(
            payoff_id=payoff_id,
            currency=currency,
            outputs=(
                ProcessingOutputLeg(
                    leg_id="gasoline",
                    price_key=_text(gasoline_price_key, "gasoline_price_key"),
                    yield_ratio=gr / cr,
                    normalisation=gasoline_normalisation,
                ),
                ProcessingOutputLeg(
                    leg_id="distillate",
                    price_key=_text(distillate_price_key, "distillate_price_key"),
                    yield_ratio=dr / cr,
                    normalisation=distillate_normalisation,
                ),
            ),
            inputs=(
                ProcessingInputLeg(
                    leg_id="crude_oil",
                    price_key=_text(crude_price_key, "crude_price_key"),
                    input_ratio=Decimal("1"),
                    normalisation=crude_normalisation,
                ),
            ),
            **kwargs,
        )
