"""Inputs for a future valuation engine (section 25.3).

For a simple fixed-quantity, single-settlement forward a pricing engine
might use ``V = Q * D(t, T) * (F(t, T) - K)``. This module supplies ``Q``,
``K``, ``F``, ``D`` and ``T`` (and the FX forward where currencies differ)
but deliberately computes no value. It also flags every feature that makes
that simple framework inadequate: several fixing or payment dates, fixing
and payment on different dates, a variable or elected quantity, embedded
optionality, cross-currency settlement, conditions, and collateral, so a
model can decide what it must handle. Physical delivery alone is not a
complexity: a single-lot physical forward has the same ``Q(F - K)``
economics; it is reported in ``physical``.

``K`` is the agreed fixed price, or for a floating-price forward the final
determined contractual price once pricing has fully resolved. Collateral is
flagged when supplied, or when the context's clearing provider returns a
clearing or collateral record for the forward.

Market inputs are supplied directly or read from the context's curve
providers. Contractual resolution never needs them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ..exceptions import ForwardValidationError
from ..resolution.engine import ForwardResolutionEngine, ResolutionInputs, _unwrap
from .requirements import (
    CurveAssignment,
    MarketDataRequirements,
    market_data_requirements,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ValuationInputs:
    """Model inputs only; no present value, mark or sensitivity is computed here.

    ``signed_quantity`` is positive for the long (buying) side.
    """

    instrument_id: str
    as_of: datetime
    signed_quantity: Decimal | None
    quantity_unit: str
    contract_price: Decimal | None
    forward_price: Decimal | None
    discount_factor: Decimal | None
    payment_date: date | None
    quotation_currency: str | None
    settlement_currency: str | None
    fx_forward_rate: Decimal | None
    market_data: MarketDataRequirements
    complexity: tuple[str, ...]
    missing: tuple[str, ...]
    physical: bool = False
    contract_price_source: str | None = None
    collateral: object = None

    @property
    def complete(self) -> bool:
        return not self.missing

    @property
    def simple_formula_applicable(self) -> bool:
        """True only when every input is present and no feature needs a richer model."""
        return self.complete and not self.complexity


def _decimal(value, name):
    return None if value is None else _exact_decimal(value, name)


def complexity_flags(contract, resolution, *, collateralised: bool = False) -> tuple[str, ...]:
    flags = []
    fixing_dates = resolution.periods.fixing_dates
    payments = resolution.periods.payment_dates
    if len(fixing_dates) > 1:
        flags.append("multiple_fixing_dates")
    if fixing_dates and payments and fixing_dates[-1] != payments[-1]:
        flags.append("fixing_payment_date_mismatch")
    if len(payments) > 1:
        flags.append("multiple_payment_dates")
    quantity = contract.instrument.get_quantity_definition()
    if quantity.basis != "fixed" or (contract.choices and contract.choices.quantity_range):
        flags.append("variable_quantity")
    if resolution.flexibility.granted:
        flags.append("embedded_optionality")
    if contract.instrument.pricing_terms.currency not in (None, contract.currency):
        flags.append("cross_currency")
    if contract.condition_id:
        flags.append("conditional")
    if collateralised:
        flags.append("collateral")
    return tuple(flags)


def valuation_inputs(item, context, *, inputs: ResolutionInputs | None = None,
                     curves: CurveAssignment | None = None, forward_price=None, discount_factor=None,
                     fx_forward_rate=None, collateralised: bool = False, collateral=None,
                     engine: ForwardResolutionEngine | None = None) -> ValuationInputs:
    """Gather ``Q``, ``K``, ``F``, ``D``, ``T`` (and FX) for one forward at the context's cutoff."""
    contract = _unwrap(item)
    resolution = (engine or ForwardResolutionEngine()).resolve_contract(contract, context, inputs)
    observations = inputs.observations if inputs is not None else ()
    requirements = market_data_requirements(contract, as_of=resolution.as_of, curves=curves,
                                            observations=observations)
    payment_date = resolution.settlement.payment_date
    quantity = resolution.quantities.payable
    signed = None if quantity is None else contract.direction.sign * quantity
    terms = contract.instrument.pricing_terms
    contract_price, price_source = terms.fixed_price, "fixed" if terms.fixed_price is not None else None
    if contract_price is None and resolution.pricing.status == "resolved" and not resolution.pricing.provisional:
        contract_price, price_source = resolution.pricing.unit_price, "determined"
    if collateral is None and context.clearing_provider is not None:
        collateral = context.clearing_provider.get_clearing_record(contract.instrument.instrument_id,
                                                                   context=context)
    forward_price = _decimal(forward_price, "forward price")
    if forward_price is None and context.forward_curve_provider is not None:
        forward_price = _decimal(context.forward_curve_provider.get_forward_price(
            requirements.curve_key, curve_id=requirements.forward_curve_id, context=context), "forward price")
    discount_factor = _decimal(discount_factor, "discount factor")
    if discount_factor is None and context.discount_curve_provider is not None and payment_date is not None:
        discount_factor = _decimal(context.discount_curve_provider.get_discount_factor(
            requirements.discount_curve_id, payment_date, context=context), "discount factor")
    if discount_factor is not None and discount_factor <= 0:
        raise ForwardValidationError("A discount factor must be positive")
    fx_rate = _decimal(fx_forward_rate, "FX forward rate")
    pair = next(iter(requirements.fx_curve_ids), None)
    if fx_rate is None and pair and context.fx_curve_provider is not None and payment_date is not None:
        fx_rate = _decimal(context.fx_curve_provider.get_fx_forward(
            pair, curve_id=requirements.fx_curve_ids[pair], value_date=payment_date, context=context), "FX rate")
    missing = [name for name, value in (("quantity", signed), ("contract_price", contract_price),
                                        ("forward_price", forward_price), ("discount_factor", discount_factor),
                                        ("payment_date", payment_date)) if value is None]
    if pair and fx_rate is None:
        missing.append(f"fx_forward:{pair}")
    return ValuationInputs(
        instrument_id=resolution.instrument_id, as_of=resolution.as_of, signed_quantity=signed,
        quantity_unit=requirements.quantity_unit, contract_price=contract_price, forward_price=forward_price,
        discount_factor=discount_factor, payment_date=payment_date, quotation_currency=terms.currency,
        settlement_currency=contract.currency, fx_forward_rate=fx_rate, market_data=requirements,
        complexity=complexity_flags(contract, resolution, collateralised=collateralised or collateral is not None),
        missing=tuple(missing), physical=not contract.financial, contract_price_source=price_source,
        collateral=collateral,
    )


__all__ = ["ValuationInputs", "complexity_flags", "valuation_inputs"]
