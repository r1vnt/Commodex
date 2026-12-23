"""Shared terms for industrial commodity forwards.

Every industrial family wraps one generic forward contract through
:class:`IndustrialForward` and adds its own product terms. The specialised
terms the families share live here:

* **Multi-period supply and minimum orders** -- :class:`SupplyProgramme`
  holds a contractual :class:`~..quantities.scheduled.QuantitySchedule` and
  checks purchase orders (call-offs) against it and against
  :class:`OrderTerms` (minimum, multiple, maximum, lead time).
* **Production batch identity** -- :class:`ProductionBatch` records a
  manufactured batch and :class:`BatchRequirements` checks manufacturer,
  plant, age and certificates.
* **Composition, concentration and purity** -- contractual
  :class:`~..commodity.QualityLimit` records on measured attributes.
* **Packaging** -- :class:`PackagingRequirement`.
* **Quality acceptance** -- :class:`AcceptanceTerms` decides acceptance,
  acceptance with a price discount, rejection, pending or deemed acceptance.
* **Price escalation and cost-indexed consideration** --
  :func:`cost_indexed_price` builds a cost-pass-through formula on the
  existing :func:`~..pricing.escalation.escalating_price`.
* **Manufacturer and origin references**, **substitution eligibility**
  (the section 10 :class:`~..flexibility.substitution.ProductSubstitutionRight`)
  and **scheduled capacity** (:class:`CapacityRequirement`).

Long-term master supply agreements are expected to compose several of these
forwards in the dedicated Physical package; nothing here owns that agreement.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from types import MappingProxyType

from ....core.units import Q_
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import (
    CommodityForward,
    QualityCheck,
    QualityLimit,
    check_quality,
    fraction,
    references,
)
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..flexibility.substitution import ProductSubstitutionRight
from ..pricing.escalation import escalating_price
from ..quantities.fixed import FlowRate, QuantityAmount
from ..quantities.scheduled import QuantitySchedule

__all__ = [
    "AcceptanceDecision",
    "AcceptanceStatus",
    "AcceptanceTerms",
    "BatchRequirements",
    "CapacityRequirement",
    "CostComponent",
    "IndustrialForward",
    "OrderTerms",
    "PackagingRequirement",
    "PeriodSupply",
    "ProductionBatch",
    "PurchaseOrder",
    "SupplyProgramme",
    "cost_indexed_price",
]


def _quantity(value, name: str, *, allow_zero: bool = False) -> QuantityAmount:
    if not isinstance(value, QuantityAmount):
        raise ForwardValidationError(f"{name} must be a QuantityAmount")
    if value.magnitude < 0 or (value.magnitude == 0 and not allow_zero):
        raise ForwardValidationError(f"{name} must be positive")
    return value


def _in(quantity: QuantityAmount, unit: str) -> Fraction:
    return quantity.exact if quantity.unit == unit else quantity.to(unit).exact


# --------------------------------------------------------------------------- orders and supply schedules


@dataclass(frozen=True, slots=True, kw_only=True)
class OrderTerms:
    """Minimum, maximum and multiple for each order, and the notice it needs (calendar days)."""

    minimum_order: QuantityAmount | None = None
    maximum_order: QuantityAmount | None = None
    order_multiple: QuantityAmount | None = None
    lead_time_days: int = 0

    def __post_init__(self):
        for name in ("minimum_order", "maximum_order", "order_multiple"):
            if getattr(self, name) is not None:
                _quantity(getattr(self, name), name)
        if type(self.lead_time_days) is not int or self.lead_time_days < 0:
            raise ForwardValidationError("lead_time_days must be a non-negative whole number")
        if self.minimum_order is not None and self.maximum_order is not None and \
                _in(self.minimum_order, self.maximum_order.unit) > self.maximum_order.exact:
            raise ForwardValidationError("The minimum order cannot exceed the maximum order")

    def problems(self, quantity: QuantityAmount, *, ordered_on: date, delivery_date: date) -> tuple[str, ...]:
        _quantity(quantity, "order quantity")
        found = []
        if self.minimum_order is not None and _in(quantity, self.minimum_order.unit) < self.minimum_order.exact:
            found.append(f"order of {quantity.magnitude} {quantity.unit} is below the minimum order "
                         f"{self.minimum_order.magnitude} {self.minimum_order.unit}")
        if self.maximum_order is not None and _in(quantity, self.maximum_order.unit) > self.maximum_order.exact:
            found.append(f"order of {quantity.magnitude} {quantity.unit} is above the maximum order "
                         f"{self.maximum_order.magnitude} {self.maximum_order.unit}")
        if self.order_multiple is not None:
            steps = _in(quantity, self.order_multiple.unit) / self.order_multiple.exact
            if steps.denominator != 1:
                found.append(f"order is not a multiple of {self.order_multiple.magnitude} {self.order_multiple.unit}")
        if (delivery_date - ordered_on).days < self.lead_time_days:
            found.append(f"order gives {(delivery_date - ordered_on).days} days notice; "
                         f"{self.lead_time_days} are required")
        return tuple(found)


@dataclass(frozen=True, slots=True, kw_only=True)
class PurchaseOrder:
    """A call-off against the supply programme for delivery on ``delivery_date``."""

    order_id: str
    quantity: QuantityAmount
    ordered_on: date
    delivery_date: date

    def __post_init__(self):
        object.__setattr__(self, "order_id", _text(self.order_id, "order_id"))
        _quantity(self.quantity, "order quantity")
        for name in ("ordered_on", "delivery_date"):
            if not isinstance(getattr(self, name), date):
                raise ForwardValidationError(f"{name} must be a date")
        if self.delivery_date < self.ordered_on:
            raise ForwardValidationError("An order cannot be delivered before it is placed")


@dataclass(frozen=True, slots=True)
class PeriodSupply:
    """One schedule period: what was scheduled, what has been ordered and what is left."""

    label: str
    scheduled: QuantityAmount
    ordered: QuantityAmount
    order_ids: tuple[str, ...]

    @property
    def remaining(self) -> QuantityAmount:
        """Scheduled minus ordered; negative when orders exceed the schedule (within tolerance)."""
        return self.scheduled - self.ordered


@dataclass(frozen=True, slots=True, kw_only=True)
class SupplyProgramme:
    """A multi-period supply schedule with per-order terms.

    Orders in a period may exceed its scheduled quantity by at most
    ``period_tolerance`` (a fraction). An order belongs to the period that
    covers its delivery date.
    """

    schedule: QuantitySchedule
    order_terms: OrderTerms | None = None
    period_tolerance: Decimal = Decimal(0)

    def __post_init__(self):
        if not isinstance(self.schedule, QuantitySchedule):
            raise ForwardValidationError("Expected a quantity schedule")
        if self.order_terms is not None and not isinstance(self.order_terms, OrderTerms):
            raise ForwardValidationError("Expected order terms")
        object.__setattr__(self, "period_tolerance", fraction(self.period_tolerance, "period tolerance"))

    @property
    def unit(self) -> str:
        return self.schedule.unit

    def period_for(self, day: date):
        for entry in self.schedule.entries:
            if entry.covers(day):
                return entry
        return None

    def check_order(self, order: PurchaseOrder, existing: Iterable[PurchaseOrder] = ()) -> tuple[str, ...]:
        """Problems with ``order`` given the orders already accepted in ``existing``."""
        if not isinstance(order, PurchaseOrder):
            raise ForwardValidationError("Expected a purchase order")
        entry = self.period_for(order.delivery_date)
        if entry is None:
            return (f"delivery on {order.delivery_date} is outside every scheduled supply period",)
        found = list(self.order_terms.problems(order.quantity, ordered_on=order.ordered_on,
                                               delivery_date=order.delivery_date) if self.order_terms else ())
        prior = [o for o in existing if o.order_id != order.order_id and entry.covers(o.delivery_date)]
        total = sum((_in(o.quantity, self.unit) for o in prior), Fraction(0)) + _in(order.quantity, self.unit)
        limit = entry.amount.exact * (1 + Fraction(self.period_tolerance))
        if total > limit:
            found.append(f"orders for {entry.label} would total {QuantityAmount.from_fraction(total, self.unit).magnitude}"
                         f" {self.unit}, above the scheduled {entry.amount.magnitude} plus tolerance")
        return tuple(found)

    def position(self, orders: Iterable[PurchaseOrder]) -> tuple[PeriodSupply, ...]:
        orders = tuple(orders)
        if len({o.order_id for o in orders}) != len(orders):
            raise ForwardValidationError("Order ids must be unique")
        placed = set()
        result = []
        for entry in self.schedule.entries:
            inside = [o for o in orders if entry.covers(o.delivery_date)]
            placed.update(o.order_id for o in inside)
            total = sum((_in(o.quantity, self.unit) for o in inside), Fraction(0))
            result.append(PeriodSupply(entry.label, entry.amount, QuantityAmount.from_fraction(total, self.unit),
                                       tuple(o.order_id for o in inside)))
        if stray := [o.order_id for o in orders if o.order_id not in placed]:
            raise ForwardValidationError(f"Orders {stray} fall outside every scheduled supply period")
        return tuple(result)


# --------------------------------------------------------------------------- batches


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionBatch:
    """A manufactured batch: who made it, where, when, how much, and its measured attributes."""

    batch_id: str
    manufacturer: str
    produced_on: date
    quantity: QuantityAmount
    plant: str | None = None
    measurements: Mapping[str, Decimal] = field(default_factory=dict)
    certificates: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "batch_id", _text(self.batch_id, "batch_id"))
        object.__setattr__(self, "manufacturer", _text(self.manufacturer, "manufacturer"))
        if self.plant is not None:
            object.__setattr__(self, "plant", _text(self.plant, "plant"))
        if not isinstance(self.produced_on, date):
            raise ForwardValidationError("produced_on must be a date")
        _quantity(self.quantity, "batch quantity")
        measured = {_text(k, "attribute"): _exact_decimal(v, k) for k, v in dict(self.measurements).items()}
        object.__setattr__(self, "measurements", MappingProxyType(measured))
        object.__setattr__(self, "certificates", references(self.certificates, "certificate"))


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchRequirements:
    """Approved manufacturers and plants, a maximum batch age at delivery, and required certificates."""

    approved_manufacturers: tuple[str, ...] = ()
    approved_plants: tuple[str, ...] = ()
    maximum_age_days: int | None = None
    required_certificates: tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("approved_manufacturers", "approved_plants", "required_certificates"):
            object.__setattr__(self, name, references(getattr(self, name), name))
        if self.maximum_age_days is not None and (type(self.maximum_age_days) is not int or self.maximum_age_days < 0):
            raise ForwardValidationError("maximum_age_days must be a non-negative whole number")

    def problems(self, batch: ProductionBatch, *, delivered_on: date) -> tuple[str, ...]:
        if not isinstance(batch, ProductionBatch):
            raise ForwardValidationError("Expected a production batch")
        found = []
        if self.approved_manufacturers and batch.manufacturer not in self.approved_manufacturers:
            found.append(f"manufacturer {batch.manufacturer} is not approved")
        if self.approved_plants:
            if batch.plant is None:
                found.append("the producing plant is not identified")
            elif batch.plant not in self.approved_plants:
                found.append(f"plant {batch.plant} is not approved")
        if delivered_on < batch.produced_on:
            found.append(f"batch {batch.batch_id} is delivered before it was produced")
        elif self.maximum_age_days is not None and (delivered_on - batch.produced_on).days > self.maximum_age_days:
            found.append(f"batch {batch.batch_id} is {(delivered_on - batch.produced_on).days} days old; "
                         f"the maximum is {self.maximum_age_days}")
        if missing := [c for c in self.required_certificates if c not in batch.certificates]:
            found.append(f"missing certificates {missing}")
        return tuple(found)


# --------------------------------------------------------------------------- packaging


@dataclass(frozen=True, slots=True, kw_only=True)
class PackagingRequirement:
    """The agreed packaging type and, for packed goods, the nominal unit size and its tolerance."""

    packaging_type: str
    unit_size: QuantityAmount | None = None
    unit_tolerance: Decimal = Decimal(0)
    labelling: tuple[str, ...] = ()
    reference: str = ""

    def __post_init__(self):
        object.__setattr__(self, "packaging_type", _text(self.packaging_type, "packaging type"))
        if self.unit_size is not None:
            _quantity(self.unit_size, "unit size")
        object.__setattr__(self, "unit_tolerance", fraction(self.unit_tolerance, "unit tolerance"))
        object.__setattr__(self, "labelling", references(self.labelling, "labelling"))

    def problems(self, *, packaging_type: str, total: QuantityAmount, units: int | None = None,
                 labels: Iterable[str] = ()) -> tuple[str, ...]:
        found = []
        if packaging_type != self.packaging_type:
            found.append(f"packed in {packaging_type}, not {self.packaging_type}")
        if self.unit_size is not None:
            if units is None:
                raise MissingForwardInputError("Supply the number of packed units")
            if type(units) is not int or units <= 0:
                raise ForwardValidationError("The number of packed units must be a positive whole number")
            average = _in(total, self.unit_size.unit) / units
            low = self.unit_size.exact * (1 - Fraction(self.unit_tolerance))
            high = self.unit_size.exact * (1 + Fraction(self.unit_tolerance))
            if not low <= average <= high:
                found.append(f"average unit of {QuantityAmount.from_fraction(average, self.unit_size.unit).magnitude} "
                             f"{self.unit_size.unit} is outside the nominal "
                             f"{self.unit_size.magnitude} {self.unit_size.unit} and its tolerance")
        if missing := [label for label in self.labelling if label not in set(labels)]:
            found.append(f"missing labelling {missing}")
        return tuple(found)


# --------------------------------------------------------------------------- quality acceptance


class AcceptanceStatus(StrEnum):
    ACCEPTED = "accepted"
    ACCEPTED_WITH_ADJUSTMENT = "accepted_with_adjustment"
    REJECTABLE = "rejectable"
    PENDING = "pending"
    DEEMED_ACCEPTED = "deemed_accepted"


@dataclass(frozen=True, slots=True)
class AcceptanceDecision:
    status: AcceptanceStatus
    check: QualityCheck
    discount_per_unit: Decimal
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class AcceptanceTerms:
    """How delivered quality turns into acceptance.

    * Within ``limits``: accepted.
    * Outside ``limits`` but within ``rejection_limits`` for that attribute,
      with a ``discount_rates`` entry: accepted with a per-unit price discount
      of rate x the distance outside the limit.
    * Otherwise outside a limit: the buyer may reject.
    * A measurement still missing leaves the decision pending until
      ``inspection_days`` after delivery; after that the goods are deemed
      accepted if ``deemed_acceptance`` is set.
    """

    limits: tuple[QualityLimit, ...]
    rejection_limits: tuple[QualityLimit, ...] = ()
    discount_rates: Mapping[str, Decimal] = field(default_factory=dict)
    inspection_days: int | None = None
    deemed_acceptance: bool = False
    sampling_reference: str = ""

    def __post_init__(self):
        limits = tuple(self.limits)
        if not limits or any(not isinstance(limit, QualityLimit) for limit in limits):
            raise ForwardValidationError("Acceptance terms need quality limits")
        rejection = tuple(self.rejection_limits)
        if any(not isinstance(limit, QualityLimit) for limit in rejection):
            raise ForwardValidationError("Expected quality limits for rejection")
        attributes = {limit.attribute_id for limit in limits}
        if stray := {limit.attribute_id for limit in rejection} - attributes:
            raise ForwardValidationError(f"Rejection limits for unlisted attributes {sorted(stray)}")
        rates = {k: _exact_decimal(v, f"{k} discount rate") for k, v in dict(self.discount_rates).items()}
        if stray := set(rates) - attributes:
            raise ForwardValidationError(f"Discount rates for unlisted attributes {sorted(stray)}")
        if any(rate < 0 for rate in rates.values()):
            raise ForwardValidationError("Discount rates must be non-negative")
        if self.inspection_days is not None and (type(self.inspection_days) is not int or self.inspection_days < 0):
            raise ForwardValidationError("inspection_days must be a non-negative whole number")
        if self.deemed_acceptance and self.inspection_days is None:
            raise ForwardValidationError("Deemed acceptance needs an inspection period")
        object.__setattr__(self, "limits", limits)
        object.__setattr__(self, "rejection_limits", rejection)
        object.__setattr__(self, "discount_rates", MappingProxyType(rates))

    def assess(self, measurements: Mapping[str, object], *, delivered_on: date, as_of: date) -> AcceptanceDecision:
        check = check_quality(self.limits, measurements)
        window_closed = self.inspection_days is not None and as_of > delivered_on + timedelta(days=self.inspection_days)
        reasons, discount, rejectable = [], Decimal(0), False
        widest = {limit.attribute_id: limit for limit in self.rejection_limits}
        for limit in self.limits:
            if limit.attribute_id not in check.breaches:
                continue
            value = _exact_decimal(measurements[limit.attribute_id], limit.attribute_id)
            outer = widest.get(limit.attribute_id)
            rate = self.discount_rates.get(limit.attribute_id)
            if outer is None or rate is None or outer.breach(value) is not None:
                rejectable = True
                reasons.append(check.breaches[limit.attribute_id])
                continue
            distance = (limit.minimum - value) if limit.minimum is not None and value < limit.minimum \
                else value - limit.maximum
            discount += rate * distance
            reasons.append(f"{check.breaches[limit.attribute_id]}; discounted {rate * distance} per unit")
        if rejectable:
            status = AcceptanceStatus.REJECTABLE
        elif check.missing:
            if window_closed and self.deemed_acceptance:
                status = AcceptanceStatus.DEEMED_ACCEPTED
                reasons.append(f"not inspected within {self.inspection_days} days: {list(check.missing)}")
            else:
                status = AcceptanceStatus.PENDING
                reasons.append(f"awaiting measurements {list(check.missing)}")
        elif discount:
            status = AcceptanceStatus.ACCEPTED_WITH_ADJUSTMENT
        else:
            status = AcceptanceStatus.ACCEPTED
        return AcceptanceDecision(status, check, discount, tuple(reasons))


# --------------------------------------------------------------------------- cost-indexed consideration


@dataclass(frozen=True, slots=True)
class CostComponent:
    """One cost input: its share of the price and its current and base index values.

    ``current`` and ``base`` are numbers, contract parameter names, or dated
    price fixings, exactly as :func:`escalating_price` accepts them.
    """

    name: str
    weight: Decimal
    current: object
    base: object

    def __post_init__(self):
        object.__setattr__(self, "name", _text(self.name, "cost component"))
        object.__setattr__(self, "weight", fraction(self.weight, f"{self.name} weight"))


def cost_indexed_price(base_price, components: Iterable[CostComponent], *, fixed_share, **terms):
    """``P = P0 x (fixed_share + sum_i w_i I_i / I_i,0)``, where the shares sum to one.

    Built on :func:`escalating_price` (whose factor ``1 + sum w (I/I0 - 1)``
    is the same formula when the weights and fixed share sum to one), so its
    ``threshold``, ``factor_cap``, ``factor_floor``, ``cap_price`` and
    ``floor_price`` options apply unchanged.
    """
    components = tuple(components)
    if not components or any(not isinstance(c, CostComponent) for c in components):
        raise ForwardValidationError("A cost-indexed price needs cost components")
    if len({c.name for c in components}) != len(components):
        raise ForwardValidationError("Cost component names must be unique")
    fixed = fraction(fixed_share, "fixed share")
    if fixed + sum(c.weight for c in components) != 1:
        raise ForwardValidationError("The fixed share and component weights must sum to one")
    return escalating_price(base_price, factors=[(c.current, c.base, c.weight) for c in components], **terms)


# --------------------------------------------------------------------------- capacity


@dataclass(frozen=True, slots=True, kw_only=True)
class CapacityRequirement:
    """Capacity the supplier must hold available over ``[start, end)``, e.g. 500 Nm^3/hour."""

    capacity: FlowRate
    start: date
    end: date
    minimum_availability: Decimal = Decimal(1)
    reference: str = ""

    def __post_init__(self):
        if not isinstance(self.capacity, FlowRate) or self.capacity.magnitude <= 0:
            raise ForwardValidationError("A capacity requirement needs a positive delivery rate")
        if not isinstance(self.start, date) or not isinstance(self.end, date) or self.end <= self.start:
            raise ForwardValidationError("A capacity period needs dates with end after start")
        availability = fraction(self.minimum_availability, "minimum availability")
        if availability == 0:
            raise ForwardValidationError("Minimum availability must be positive")
        object.__setattr__(self, "minimum_availability", availability)

    def _rate(self, rate: FlowRate) -> Decimal:
        if not isinstance(rate, FlowRate):
            raise ForwardValidationError("Expected a delivery rate")
        if rate.unit == self.capacity.unit:
            return rate.magnitude
        return Decimal(str(Q_(rate.magnitude, rate.unit).to(self.capacity.unit).magnitude))

    def exceedances(self, demand: Mapping[str, FlowRate]) -> dict[str, Decimal]:
        """Demand above the reserved capacity, by interval label, in the capacity unit."""
        return {label: self._rate(rate) - self.capacity.magnitude for label, rate in demand.items()
                if self._rate(rate) > self.capacity.magnitude}

    def availability_shortfall(self, *, available_hours, total_hours) -> Decimal:
        """How far measured availability falls below the minimum (zero when met)."""
        available, total = _exact_decimal(available_hours, "available hours"), _exact_decimal(total_hours, "hours")
        if total <= 0 or not 0 <= available <= total:
            raise ForwardValidationError("Available hours must lie between zero and a positive total")
        return max(self.minimum_availability - available / total, Decimal(0))

    def reserved_quantity(self) -> QuantityAmount:
        """What the reserved rate delivers over the whole period."""
        return self.capacity.over(self.end - self.start)


# --------------------------------------------------------------------------- the forward


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustrialForward(CommodityForward):
    """A forward on an industrial product with the shared specialised terms.

    Packaging, batches, acceptance, a supply programme and capacity only
    apply to physical delivery.
    """

    origins: tuple[str, ...] = ()
    quality: tuple[QualityLimit, ...] = ()
    packaging: PackagingRequirement | None = None
    batches: BatchRequirements | None = None
    acceptance: AcceptanceTerms | None = None
    supply: SupplyProgramme | None = None
    substitution: ProductSubstitutionRight | None = None
    capacity: tuple[CapacityRequirement, ...] = ()

    def __post_init__(self):
        CommodityForward.__post_init__(self)
        object.__setattr__(self, "origins", references(self.origins, "origin"))
        quality = tuple(self.quality)
        if any(not isinstance(limit, QualityLimit) for limit in quality):
            raise ForwardValidationError("Expected quality limits")
        object.__setattr__(self, "quality", quality)
        object.__setattr__(self, "capacity", tuple(self.capacity))
        for name, kind in (("packaging", PackagingRequirement), ("batches", BatchRequirements),
                           ("acceptance", AcceptanceTerms), ("supply", SupplyProgramme),
                           ("substitution", ProductSubstitutionRight)):
            value = getattr(self, name)
            if value is None:
                continue
            if not isinstance(value, kind):
                raise ForwardValidationError(f"Expected {kind.__name__} for {name}")
            if name != "substitution":
                self.require_physical(name)
        if any(not isinstance(c, CapacityRequirement) for c in self.capacity):
            raise ForwardValidationError("Expected capacity requirements")
        if self.capacity:
            self.require_physical("capacity")
        if self.supply is not None and self.quantity_unit is not None:
            try:
                QuantityAmount.zero(self.supply.unit).to(self.quantity_unit)
            except ForwardValidationError as exc:
                raise ForwardValidationError("The supply schedule unit must match the contract quantity") from exc

    def check_origin(self, origin: str) -> str | None:
        if self.origins and origin not in self.origins:
            return f"origin {origin} is not an agreed origin"
        return None

    def check_quality(self, measurements: Mapping[str, object]) -> QualityCheck:
        return check_quality(self.quality, measurements)

    def check_batch(self, batch: ProductionBatch, *, delivered_on: date) -> tuple[str, ...]:
        """Batch identity problems plus any quality breach in the batch's own measurements."""
        found = list(self.batches.problems(batch, delivered_on=delivered_on) if self.batches else ())
        found.extend(self.check_quality(batch.measurements).breaches.values())
        return tuple(found)

    def accept(self, measurements: Mapping[str, object], *, delivered_on: date, as_of: date) -> AcceptanceDecision:
        if self.acceptance is None:
            raise MissingForwardInputError("The contract has no acceptance terms")
        return self.acceptance.assess(measurements, delivered_on=delivered_on, as_of=as_of)

    def substitutable(self, product_id: str) -> bool:
        if self.substitution is None:
            return False
        return product_id in {s.product_id for s in self.substitution.substitutes}
