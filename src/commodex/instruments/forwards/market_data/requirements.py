"""Market data a forward declares for later valuation (section 25.1).

The forward never chooses or builds a curve. It describes what an
economically comparable curve must match (commodity, delivery period,
location, grade, quotation unit and currency) as a :class:`CurveKey`, and a
supplied :class:`CurveAssignment` maps those needs to curve identifiers.
Unassigned curves stay declared with no identifier.

Curves are valuation-model inputs, not contractual observations: they are
exported as Base observation requirements of the valuation types
(``forward_curve``, ``discount_curve``, ``fx_forward_curve``) marked not
required, so contractual resolution never waits for them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

from ...base.types import ObservationRequirement
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..references import CommodityReference, GradeReference, LocationReference
from ..resolution.dates import split_fixings


def _optional_text(value, name):
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ForwardValidationError(f"{name} must be non-empty text")
    return value.strip()


@dataclass(frozen=True, slots=True, kw_only=True)
class CurveKey:
    """What a comparable forward curve must match."""

    commodity: CommodityReference
    quotation_unit: str | None
    quotation_currency: str | None
    delivery_start: date | None = None
    delivery_end: date | None = None
    location: LocationReference | None = None
    grade: GradeReference | None = None

    def descriptor(self) -> str:
        """A stable text form of the key, used to reference a curve that has not been assigned yet."""
        parts = [self.commodity.commodity_id, self.quotation_currency or "-", self.quotation_unit or "-",
                 self.delivery_start.isoformat() if self.delivery_start else "-",
                 self.delivery_end.isoformat() if self.delivery_end else "-",
                 self.location.location_id if self.location else "-", self.grade.grade_id if self.grade else "-"]
        return "|".join(parts)


@dataclass(frozen=True, slots=True, kw_only=True)
class CurveAssignment:
    """Curve identifiers chosen outside the forward package.

    ``fx_curves`` maps ``"BASE/QUOTE"`` currency pairs to FX forward curve ids.
    """

    forward_curve_id: str | None = None
    discount_curve_id: str | None = None
    fx_curves: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "forward_curve_id", _optional_text(self.forward_curve_id, "forward_curve_id"))
        object.__setattr__(self, "discount_curve_id", _optional_text(self.discount_curve_id, "discount_curve_id"))
        object.__setattr__(self, "fx_curves", {str(k): _optional_text(v, "fx curve id")
                                               for k, v in dict(self.fx_curves).items()})


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingRequirement:
    name: str
    observable_id: str
    observation_date: date | None
    role: str
    observed: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversionParameter:
    """A physical conversion the price-to-quantity step needs.

    ``factor`` is set when the units convert by definition (e.g. gal to bbl);
    otherwise a contractual factor (such as a density) must be supplied.
    """

    from_unit: str
    to_unit: str
    factor: object = None
    contractual_factor_required: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketDataRequirements:
    """Every market input a valuation of this forward would need (section 25.1)."""

    instrument_id: str
    commodity: CommodityReference
    curve_key: CurveKey
    forward_curve_id: str | None
    discount_curve_id: str | None
    fx_curve_ids: dict[str, str | None]
    quantity_unit: str
    quotation_unit: str | None
    quotation_currency: str | None
    settlement_currency: str | None
    payment_dates: tuple[date, ...]
    pricing_benchmarks: tuple[str, ...]
    historical_fixings: tuple[FixingRequirement, ...]
    future_fixings: tuple[FixingRequirement, ...]
    conversions: tuple[ConversionParameter, ...]

    @property
    def missing_curves(self) -> tuple[str, ...]:
        missing = []
        if self.forward_curve_id is None:
            missing.append("forward_curve")
        if self.discount_curve_id is None:
            missing.append("discount_curve")
        missing.extend(f"fx_forward_curve:{pair}" for pair, cid in self.fx_curve_ids.items() if cid is None)
        return tuple(missing)

    def as_observation_requirements(self) -> tuple[ObservationRequirement, ...]:
        """Curves as Base valuation-input requirements (never contractual: ``required=False``).

        An unassigned curve is referenced by ``unassigned:`` plus what it must match.
        """
        key = self.curve_key.descriptor()
        items = [ObservationRequirement(
            observation_type="forward_curve", requirement_id=f"{self.instrument_id}:forward_curve",
            reference_id=self.forward_curve_id or f"unassigned:forward:{key}", unit=self.quotation_unit,
            currency=self.quotation_currency, required=False, description="Comparable forward curve for valuation")]
        items.append(ObservationRequirement(
            observation_type="discount_curve", requirement_id=f"{self.instrument_id}:discount_curve",
            reference_id=self.discount_curve_id or f"unassigned:discount:{self.settlement_currency}",
            currency=self.settlement_currency, required=False,
            description="Discount curve in the settlement currency"))
        for pair, curve_id in self.fx_curve_ids.items():
            items.append(ObservationRequirement(
                observation_type="fx_forward_curve", requirement_id=f"{self.instrument_id}:fx:{pair}",
                reference_id=curve_id or f"unassigned:fx:{pair}", required=False,
                description=f"FX forward curve for {pair}"))
        return tuple(items)


def _price_unit(quotation_unit: str | None) -> str | None:
    if not quotation_unit or "/" not in quotation_unit:
        return None
    return quotation_unit.split("/", 1)[1].strip()


def _conversions(quantity_unit: str, quotation_unit: str | None) -> tuple[ConversionParameter, ...]:
    price_unit = _price_unit(quotation_unit)
    if price_unit is None or price_unit == quantity_unit:
        return ()
    try:
        factor = QuantityAmount(1, quantity_unit).to(price_unit).magnitude
    except (ForwardValidationError, ValueError, TypeError, AttributeError):
        return (ConversionParameter(from_unit=quantity_unit, to_unit=price_unit, contractual_factor_required=True),)
    return (ConversionParameter(from_unit=quantity_unit, to_unit=price_unit, factor=factor),)


def market_data_requirements(item, *, as_of: datetime, curves: CurveAssignment | None = None,
                             observations=()) -> MarketDataRequirements:
    """Declare the forward's market data needs at ``as_of``.

    Fixings dated on or before ``as_of`` (or already observed) are
    historical; later ones are future pricing requirements.
    """
    from ..resolution.engine import _unwrap

    contract = _unwrap(item)
    curves = curves or CurveAssignment()
    if not isinstance(curves, CurveAssignment):
        raise ForwardValidationError("Expected a curve assignment")
    instrument = contract.instrument
    terms, delivery = instrument.pricing_terms, instrument.delivery_terms
    quotation_currency = terms.currency
    settlement_currency = contract.currency
    unit = instrument.get_quantity_definition().unit
    settlement_names = set()
    if contract.settlement_reference is not None:
        from ..pricing.formula import get_fixings

        settlement_names = {f.name for f in get_fixings(contract.settlement_reference)}
    observed, _ = split_fixings(contract.get_fixings(), observations, as_of)
    observed_names = {f.name for f in observed}
    historical, future = [], []
    for fixing in contract.get_fixings():
        day = fixing.key.observation_date
        record = FixingRequirement(name=fixing.name, observable_id=fixing.reference.observable_id,
                                   observation_date=day, observed=fixing.name in observed_names,
                                   role="settlement_reference" if fixing.name in settlement_names else "price")
        is_past = record.observed or (day is not None and day <= as_of.date())
        (historical if is_past else future).append(record)
    benchmarks = tuple(dict.fromkeys(f.reference.observable_id for f in contract.get_fixings()))
    if terms.benchmark_reference is not None:
        benchmarks = tuple(dict.fromkeys((*benchmarks, terms.benchmark_reference.benchmark_id)))
    fx = {}
    if quotation_currency and settlement_currency and quotation_currency != settlement_currency:
        pair = f"{quotation_currency}/{settlement_currency}"
        fx[pair] = curves.fx_curves.get(pair)
    key = CurveKey(commodity=instrument.commodity, quotation_unit=terms.quotation_unit,
                   quotation_currency=quotation_currency, delivery_start=delivery.delivery_start,
                   delivery_end=delivery.delivery_end, location=delivery.location_reference,
                   grade=delivery.grade_reference)
    return MarketDataRequirements(
        instrument_id=str(instrument.instrument_id), commodity=instrument.commodity, curve_key=key,
        forward_curve_id=curves.forward_curve_id, discount_curve_id=curves.discount_curve_id, fx_curve_ids=fx,
        quantity_unit=unit, quotation_unit=terms.quotation_unit, quotation_currency=quotation_currency,
        settlement_currency=settlement_currency, payment_dates=tuple(instrument.periods.payment_dates),
        pricing_benchmarks=benchmarks, historical_fixings=tuple(historical), future_fixings=tuple(future),
        conversions=_conversions(unit, terms.quotation_unit),
    )


__all__ = ["ConversionParameter", "CurveAssignment", "CurveKey", "FixingRequirement", "MarketDataRequirements",
           "market_data_requirements"]
