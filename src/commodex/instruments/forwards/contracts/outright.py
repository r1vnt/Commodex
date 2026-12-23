"""Composable single-forward commitments. Amounts are signed from the selected side."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ....core.units.currencies import FXFixing
from ...cashflows.money import Money, _exact_decimal
from ...observables.types import ObservationKey
from ...spot.pricing import SpotPricingResult
from ..pricing.formula import fixing_sources, get_fixings, resolve_forward_price
from ...spot.pricing.currency import settlement_amount
from ..base import ForwardInstrument
from ..context import ForwardContext
from ..enums import ForwardContractType, TradeDirection
from ..exceptions import ForwardValidationError
from ..references import GradeReference, LocationReference
from ..requirements import ForwardRequirements
from ..terms import ForwardPricingTerms
from ..types import ObservationRequirement
from ..settlement import settle_forward
from .flexible import ForwardChoices
from .prepayment import Prepayment
from .window import DeliveryWindow


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractDetermination:
    """Positive amounts are receivable. Outstanding inputs never imply a zero payment."""

    contract: "ForwardContract"
    active: bool | None
    outstanding: tuple[str, ...] = ()
    price: SpotPricingResult | None = None
    reference: SpotPricingResult | None = None
    delivery_quantity: Decimal | None = None
    delivery_date: date | None = None
    location: LocationReference | None = None
    grade: GradeReference | None = None
    consideration: Money | None = None
    balance: Money | None = None

    @property
    def is_resolved(self):
        return not self.outstanding


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardContract:
    instrument: ForwardInstrument
    direction: TradeDirection
    settlement_reference: ForwardPricingTerms | None = None
    fx_methodology: str | None = None
    price_setting_date: date | None = None
    delivery_window: DeliveryWindow | None = None
    choices: ForwardChoices | None = None
    condition_id: str | None = None
    advance: Prepayment | None = None

    def __post_init__(self):
        if not isinstance(self.instrument, ForwardInstrument):
            raise ForwardValidationError("Supply a forward definition")
        object.__setattr__(self, "direction", TradeDirection(self.direction))
        f = self.instrument
        s = f.get_settlement_definition()
        price = f.pricing_terms
        reference = self.settlement_reference
        determination = f.periods.final_price_determination
        if determination and self.price_setting_date not in (None, determination):
            raise ForwardValidationError("Conflicting price determination dates")
        if self.choices is not None and not isinstance(self.choices, ForwardChoices):
            raise ForwardValidationError("Supply contractual choices")
        if self.financial:
            if not isinstance(reference, ForwardPricingTerms) or reference.price_type == "fixed":
                raise ForwardValidationError("Financial settlement requires a reference price rule")
            if (reference.currency, reference.quotation_unit) != (price.currency, price.quotation_unit):
                raise ForwardValidationError("Convert both prices to a common contractual quotation")
            if self.delivery_window or (self.choices and (self.choices.locations or self.choices.grades)):
                raise ForwardValidationError("Financial contracts cannot require delivery elections")
        elif reference is not None:
            raise ForwardValidationError("A delivery contract uses its own price for consideration")
        if s.settlement_method == "non_deliverable" and not s.settlement_currency:
            raise ForwardValidationError("Specify the non-deliverable settlement currency")
        for name in ("condition_id", "fx_methodology"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ForwardValidationError(f"Invalid {name}")
        if self.currency != price.currency and not self.fx_methodology:
            raise ForwardValidationError("Cross-currency settlement requires a contractual FX methodology")
        if self.price_setting_date is not None:
            if type(self.price_setting_date) is not date or self.price_setting_date <= f.trade_date:
                raise ForwardValidationError("Price setting must follow the commitment")
            if price.fixed_price is not None and not price.provisional_pricing:
                raise ForwardValidationError("Cannot defer a known fixed price")
        d = f.delivery_terms
        if self.delivery_window is not None:
            w = self.delivery_window
            if not isinstance(w, DeliveryWindow) or w.start < (d.delivery_start or f.effective_date or f.trade_date):
                raise ForwardValidationError("Invalid window start")
            if d.delivery_end and w.end > d.delivery_end:
                raise ForwardValidationError("Window extends beyond the contract")
        if self.advance is not None:
            deadline = f.maturity_date if self.financial else d.delivery_start
            if self.delivery_window:
                deadline = self.delivery_window.start
            if not isinstance(self.advance, Prepayment) or not deadline or not (
                f.trade_date <= self.advance.due_date < deadline and self.advance.amount.currency == self.currency
            ):
                raise ForwardValidationError("Advance must precede performance in the agreed currency")

    @property
    def financial(self):
        return self.instrument.settlement_terms.settlement_method in ("cash", "non_deliverable")

    @property
    def currency(self):
        return self.instrument.get_settlement_definition().settlement_currency or self.instrument.pricing_terms.currency

    def get_requirements(self):
        required = self.instrument.get_requirements()
        observations = list(required.observations)
        inputs = list(required.inputs)
        events = list(required.events)
        reference = self.settlement_reference
        if reference:
            if "settlement_price" in inputs and (get_fixings(reference) or reference.benchmark_reference):
                inputs.remove("settlement_price")
            for fixing, source in fixing_sources(reference):
                observations.append(ObservationRequirement(
                    requirement_id=f"settlement:{fixing.name}", observation_type="settlement_price",
                    observable_reference=fixing.reference, currency=source.currency, unit=source.quotation_unit,
                    observation_schedule_reference=source.parameters.get("schedule_id"),
                ))
            if reference.benchmark_reference:
                observations.append(ObservationRequirement(
                    requirement_id="settlement:benchmark", observation_type="settlement_price",
                    reference_id=reference.benchmark_reference.benchmark_id,
                    currency=reference.currency, unit=reference.quotation_unit,
                ))
        if self.condition_id:
            inputs.append(self.condition_id)
        if self.price_setting_date or self.instrument.pricing_terms.benchmark_reference:
            events.append("price_setting")
            inputs.append("price_setting")
        if self.advance:
            events.append("prepayment")
        if self.delivery_window:
            inputs.append("delivery_date")
        if self.choices:
            for key, choices in (("quantity", self.choices.quantity_range), ("location", self.choices.locations),
                                 ("grade", self.choices.grades)):
                if choices:
                    inputs.append(key)
        return ForwardRequirements(observations=observations, events=events, inputs=inputs)

    def get_fixings(self):
        """Preserve exact observation keys, publication cutoffs and revision policies."""
        return tuple(fixing for terms in (self.instrument.pricing_terms, self.settlement_reference)
                     if terms is not None for fixing in get_fixings(terms))

    def _elections(self, quantity, delivery_date, location, grade, missing):
        terms = self.instrument.delivery_terms
        nominal = self.instrument.get_quantity_definition()
        if self.delivery_window:
            if delivery_date is None:
                missing.append("delivery_date")
            else:
                self.delivery_window.validate(delivery_date)
        elif delivery_date is not None:
            raise ForwardValidationError("No delivery election was granted")
        for key, selected, eligible in (("location", location, self.choices.locations if self.choices else ()),
                                         ("grade", grade, self.choices.grades if self.choices else ())):
            if selected is not None and selected not in eligible:
                raise ForwardValidationError(f"Ineligible {key}")
            if eligible and selected is None:
                missing.append(key)
        bounds = self.choices.quantity_range if self.choices else None
        if quantity is None:
            if bounds or nominal.basis != "fixed":
                missing.append("quantity")
            else:
                quantity = nominal.quantity
        else:
            quantity = _exact_decimal(quantity)
            if quantity < 0 or (bounds and not bounds[0] <= quantity <= bounds[1]):
                raise ForwardValidationError("Quantity outside contractual bounds")
            if not bounds and nominal.basis == "fixed" and quantity != nominal.quantity:
                raise ForwardValidationError("Cannot override a fixed quantity")
        return quantity, location or terms.location_reference, grade or terms.grade_reference

    def resolve(self, context: ForwardContext, *, observations=None, conditions=None, quantity=None,
                delivery_date=None, location=None, grade=None, provisional=False, recognised=None,
                fx_fixing=None, formulas=None, parameters=None, elections=(), basis_fixings=None,
                settlement_elections=(), settlement_basis_fixings=None):
        """Determine contractual consideration using explicit evidence and signed prior amounts."""
        if not isinstance(context, ForwardContext):
            raise ForwardValidationError("Supply a forward context")
        if self.condition_id:
            active = (conditions or {}).get(self.condition_id)
            if active is None:
                return ContractDetermination(contract=self, active=None, outstanding=(self.condition_id,))
            if type(active) is not bool:
                raise ForwardValidationError("Expected a confirmed boolean condition")
            if not active:
                return ContractDetermination(contract=self, active=False)
        missing = []
        f = self.instrument
        quantity, location, grade = self._elections(quantity, delivery_date, location, grade, missing)
        cutoff = context.as_of.value if context.as_of else None
        for view in (context.observation_context, context.observation_snapshot):
            if view and view.as_of:
                cutoff = min(cutoff, view.as_of)
        setting = self.price_setting_date
        if setting is None and f.pricing_terms.fixed_price is None:
            setting = f.periods.final_price_determination
        if not provisional:
            if setting and (not cutoff or cutoff.date() < setting):
                missing.append("price_setting")
            elif f.pricing_terms.benchmark_reference and not setting:
                missing.append("price_setting_date")
        info = dict(contract=self, active=True, delivery_date=delivery_date, location=location, grade=grade)
        if missing:
            return ContractDetermination(**info, outstanding=tuple(missing))
        options = dict(context=context, observations=None if observations is None else tuple(observations),
                       formulas=formulas, parameters=parameters, payable_quantity=quantity,
                       quantity_unit=f.get_quantity_definition().unit)
        price = resolve_forward_price(f.pricing_terms, **options, provisional=provisional,
                                   elections=elections, basis_fixings=basis_fixings,
                                   observation_key=ObservationKey(observation_date=setting) if setting else None)
        info["price"] = price
        missing.extend(price.outstanding)
        if self.financial:
            reference = resolve_forward_price(self.settlement_reference, **options,
                elections=settlement_elections, basis_fixings=settlement_basis_fixings,
                observation_key=ObservationKey(observation_date=f.maturity_date) if f.maturity_date else None)
            info["reference"] = reference
            missing.extend(f"settlement:{name}" for name in reference.outstanding)
        else:
            info["delivery_quantity"] = self.direction.sign * quantity
        if missing:
            return ContractDetermination(**info, outstanding=tuple(missing))
        # Both totals use the same dimensionally validated quantity and quotation scale.
        amount = reference.consideration - price.consideration if self.financial else -price.consideration
        if self.direction == TradeDirection.SELL:
            amount = -amount
        if self.currency != amount.currency:
            if fx_fixing is not None and not isinstance(fx_fixing, FXFixing):
                raise ForwardValidationError("Expected a typed FX fixing")
            if not cutoff or fx_fixing is None or fx_fixing.timestamp > cutoff:
                return ContractDetermination(**info, outstanding=(f"fx:{amount.currency}/{self.currency}",))
            if fx_fixing.methodology != self.fx_methodology or (fx_fixing.base, fx_fixing.quote) != (
                amount.currency, self.currency
            ):
                raise ForwardValidationError("Unexpected contractual FX fixing")
            amount = settlement_amount(amount, self.currency, fx_fixing=fx_fixing, as_of=cutoff)
        balance = amount if recognised is None else amount - recognised
        return ContractDetermination(**info, consideration=amount, balance=balance)

    def settle(self, context: ForwardContext, *, buyer, seller, payment_date=None, **inputs):
        """Return contractual transfers without executing delivery or payment."""
        return settle_forward(self, context, buyer=buyer, seller=seller, payment_date=payment_date, **inputs)

    # Section 24: the shared-infrastructure API. ``resolve`` above keeps its meaning (one
    # contractual determination); ``resolution`` gives the full dependency-driven resolution.

    def _api(self):
        from ..generation.api import Forward

        return Forward(self)

    def resolution(self, context: ForwardContext, inputs=None):
        return self._api().resolve(context, inputs)

    def required_observables(self, context: ForwardContext, inputs=None):
        return self._api().required_observables(context, inputs)

    def required_inputs(self, context: ForwardContext, inputs=None):
        return self._api().required_inputs(context, inputs)

    def generate_lifecycle(self, context: ForwardContext, inputs=None):
        return self._api().generate_lifecycle(context, inputs)

    def generate_obligations(self, context: ForwardContext, inputs=None):
        return self._api().generate_obligations(context, inputs)

    def generate_payoffs(self, context: ForwardContext, inputs=None):
        return self._api().generate_payoffs(context, inputs)

    def generate_cashflows(self, context: ForwardContext, inputs=None):
        return self._api().generate_cashflows(context, inputs)

    def generate_projections(self, context: ForwardContext, inputs=None, *, allocation=None):
        return self._api().generate_projections(context, inputs, allocation=allocation)

    def generate_exposures(self, context: ForwardContext, inputs=None):
        return self._api().generate_exposures(context, inputs)


def outright(instrument, *, direction, **terms):
    if instrument.contract_type != ForwardContractType.OUTRIGHT:
        raise ForwardValidationError("Expected an outright forward")
    return ForwardContract(instrument=instrument, direction=direction, **terms)
