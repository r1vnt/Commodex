"""Swap products, instruments, legs, periods, trades and packages.

==================  ===========================================================
SwapProduct         reusable template: leg kinds, frequencies, benchmarks, conventions
SwapInstrument      the agreed economic terms of one swap
SwapLeg             one payment stream, with its own schedule, quantity, price and currency
SwapLegPeriod       one calculation period of one leg, with its own fixing, determination
                    and payment state
SwapTrade           the execution: real parties for each role, agreement and trade date
SwapPackage         several swaps agreed together
ResolvedSwap        evaluated state at a stated cutoff (:mod:`.results`)
==================  ===========================================================

Every leg names a payer role and a receiver role. The swap itself has no buy
or sell flag, because one has no clear meaning for a floating-for-floating
swap; :class:`SwapTrade` maps the roles to real parties.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import ClassVar

from ..base.base import BaseInstrument
from ..base.parties import PartyRole
from ..base.types import (
    InstrumentLeg,
    InstrumentQuantity,
    InstrumentTerms,
    SettlementDefinition,
)
from .classification import SwapClassification, classify_swap
from .conventions import SwapConventions
from .enums import (
    FxApplication,
    InstrumentType,
    LegKind,
    PeriodDeterminationState,
    PeriodFixingState,
    PeriodPaymentState,
    QuantityKind,
    RateBasis,
)
from .exceptions import (
    InvalidSwapContractError,
    InvalidSwapLegError,
    InvalidSwapPackageError,
    InvalidSwapTermsError,
    InvalidSwapTradeError,
)
from .identifiers import (
    CurrencyCode,
    InstrumentId,
    InstrumentVersion,
    LegId,
    PackageId,
    PeriodId,
    ProductId,
    TradeId,
    period_id_for,
)
from .metadata import InstrumentMetadata
from .references import (
    BenchmarkReference,
    CommodityReference,
    MarketReference,
    MasterAgreementReference,
    PartyReference,
    SpecificationReference,
)
from .requirements import SwapRequirements, requirements_for
from .terms import (
    CollateralTerms,
    PeriodicFee,
    SwapFeature,
    SwapFee,
    SwapSettlementTerms,
)
from .types import LegPriceRule, LegQuantityRule, LegRounding, LegSchedule

__all__ = [
    "SwapInstrument",
    "SwapLeg",
    "SwapLegPeriod",
    "SwapLegTemplate",
    "SwapPackage",
    "SwapProduct",
    "SwapTrade",
]



def _role(value, name: str, error=InvalidSwapLegError) -> PartyRole:
    try:
        return PartyRole(value)
    except ValueError as exc:
        raise error(f"{name} {value!r} is not a party role") from exc


def _version(value) -> InstrumentVersion:
    if type(value) is int and value > 0:
        value = str(value)
    if not isinstance(value, str) or not value.strip():
        raise InvalidSwapContractError(f"Supply a version label or a positive revision number (got {value!r})")
    return InstrumentVersion(value)


# ---------------------------------------------------------------------------------------- periods


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapLegPeriod:
    """One calculation period of one leg.

    Accrual (calculation) dates are inclusive. ``fixing_start``/``fixing_end``
    are the pricing window: they bound the fixings that set the period's price
    (None on a leg with no observation), and ``fixing_dates`` lists each
    fixing day expected on the calendar the schedule was built with;
    ``determination_date`` is when the price can first be final. ``quantity``
    is the period's own quantity (None until production is reported for a
    production-linked leg). Each period carries its own fixing, determination
    and payment state, so a monthly swap can have February fixing while
    January is still unpaid.
    """

    period_id: PeriodId
    leg_id: LegId
    index: int
    accrual_start: date
    accrual_end: date
    payment_date: date
    determination_date: date
    fixing_start: date | None = None
    fixing_end: date | None = None
    quantity: Decimal | None = None  # the resolved period total
    quantity_unit: str | None = None
    quantity_rate: Decimal | None = None  # the rate it came from, kept apart from the total
    rate_basis: RateBasis | None = None
    rate_count: Decimal | None = None  # days or hours the rate was multiplied by
    notional: bool = False  # True when the quantity is a money amount, not a physical one
    year_fraction: Decimal | None = None  # financing legs only
    is_stub: bool = False
    stub_position: str | None = None
    fixing_dates: tuple[date, ...] = ()
    unadjusted_payment_date: date | None = None
    notice_date: date | None = None
    label: str | None = None  # e.g. the season name
    delivery_start: datetime | None = None
    delivery_end: datetime | None = None  # exclusive
    delivery_hours: Decimal | None = None
    fixing_calendar: str | None = None  # identity of the calendar fixing_dates were counted on
    fixing_state: PeriodFixingState = PeriodFixingState.NOT_STARTED
    determination_state: PeriodDeterminationState = PeriodDeterminationState.UNDETERMINED
    payment_state: PeriodPaymentState = PeriodPaymentState.NOT_DUE

    def __post_init__(self):
        object.__setattr__(self, "period_id", PeriodId(self.period_id))
        object.__setattr__(self, "leg_id", LegId(self.leg_id))
        for name in ("accrual_start", "accrual_end", "payment_date", "determination_date"):
            if type(getattr(self, name)) is not date:
                raise InvalidSwapLegError(f"{name} must be a date")
        if self.accrual_end < self.accrual_start:
            raise InvalidSwapLegError(f"Period {self.period_id} ends before it starts")
        if (self.fixing_start is None) != (self.fixing_end is None):
            raise InvalidSwapLegError("A fixing window states both its start and its end")
        observed = self.fixing_start is not None
        if observed:
            if self.fixing_end < self.fixing_start:
                raise InvalidSwapLegError(f"Period {self.period_id}'s fixing window ends before it starts")
            if self.determination_date < self.fixing_end:
                raise InvalidSwapLegError("A price cannot be determined before its last fixing")
        object.__setattr__(self, "fixing_state", PeriodFixingState(self.fixing_state))
        object.__setattr__(self, "determination_state", PeriodDeterminationState(self.determination_state))
        object.__setattr__(self, "payment_state", PeriodPaymentState(self.payment_state))
        if not observed and self.fixing_state not in (PeriodFixingState.NOT_REQUIRED,
                                                      PeriodFixingState.NOT_STARTED):
            raise InvalidSwapLegError("A period with no fixing window has no fixing progress")
        if not observed:
            object.__setattr__(self, "fixing_state", PeriodFixingState.NOT_REQUIRED)
        if self.quantity is not None and self.quantity < 0:
            raise InvalidSwapLegError("A period quantity is never negative")

    @property
    def days(self) -> int:
        return (self.accrual_end - self.accrual_start).days + 1

    @property
    def physical_quantity(self) -> Decimal | None:
        """The physical quantity, or None for a money notional (which has none)."""
        return None if self.notional else self.quantity

    @property
    def calculation_start(self) -> date:
        return self.accrual_start

    @property
    def calculation_end(self) -> date:
        return self.accrual_end

    @property
    def pricing_start(self) -> date | None:
        return self.fixing_start

    @property
    def pricing_end(self) -> date | None:
        return self.fixing_end

    @property
    def observed(self) -> bool:
        return self.fixing_start is not None

    def with_state(self, *, fixing: PeriodFixingState | None = None,
                   determination: PeriodDeterminationState | None = None,
                   payment: PeriodPaymentState | None = None) -> SwapLegPeriod:
        """A copy with new progress states; the period's terms are unchanged."""
        return replace(self, fixing_state=self.fixing_state if fixing is None else fixing,
                       determination_state=self.determination_state if determination is None else determination,
                       payment_state=self.payment_state if payment is None else payment)


# ---------------------------------------------------------------------------------------- legs


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapLeg:
    """One payment stream: who pays whom, on what, how much, when and in which currency."""

    leg_id: LegId
    payer: PartyRole
    receiver: PartyRole

    commodity: CommodityReference | None
    price_rule: LegPriceRule
    quantity_rule: LegQuantityRule
    schedule: LegSchedule

    payment_currency: CurrencyCode
    rounding: LegRounding = field(default_factory=LegRounding)
    description: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "leg_id", LegId(self.leg_id))
        object.__setattr__(self, "payer", _role(self.payer, "payer"))
        object.__setattr__(self, "receiver", _role(self.receiver, "receiver"))
        if self.payer is self.receiver:
            raise InvalidSwapLegError(f"Leg {self.leg_id} is paid from one role to another, not to itself")
        object.__setattr__(self, "payment_currency", CurrencyCode(self.payment_currency))
        for name, kind in (("price_rule", LegPriceRule), ("quantity_rule", LegQuantityRule),
                           ("schedule", LegSchedule), ("rounding", LegRounding)):
            if not isinstance(getattr(self, name), kind):
                raise InvalidSwapLegError(f"{name} must be a {kind.__name__}")
        if self.commodity is not None and not isinstance(self.commodity, CommodityReference):
            raise InvalidSwapLegError("commodity must be a CommodityReference")
        monetary = self.quantity_rule.monetary
        if self.kind is LegKind.FINANCING and not monetary:
            raise InvalidSwapLegError(f"Leg {self.leg_id}: a financing leg accrues on a money notional "
                                      "(QuantityKind.NOTIONAL)")
        if monetary and self.kind not in (LegKind.FINANCING, LegKind.TOTAL_RETURN):
            raise InvalidSwapLegError(f"Leg {self.leg_id}: only return and financing legs use a money notional")
        if monetary and self.kind is LegKind.TOTAL_RETURN \
                and self.quantity_rule.unit.upper() != str(self.price_rule.price_currency):
            raise InvalidSwapLegError(f"Leg {self.leg_id}: a return notional is stated in the price currency")
        if self.kind is LegKind.FINANCING:
            if self.commodity is not None:
                raise InvalidSwapLegError("A financing leg pays interest on a notional; it has no commodity")
            if self.quantity_rule.unit.upper() != str(self.price_rule.price_currency):
                raise InvalidSwapLegError("A financing leg's notional is stated in its price currency")
        elif self.commodity is None:
            raise InvalidSwapLegError(f"Leg {self.leg_id} prices a commodity; name it")
        if self.quantity_rule.rate_basis is RateBasis.HOURS and self.schedule.day_boundary is None:
            raise InvalidSwapLegError(f"Leg {self.leg_id} states a rate per hour; its schedule needs a day_boundary")
        from .pricing.conversion import price_unit_factor

        price_unit_factor(self)  # refuses a price unit that cannot be applied to the quantity unit

    @property
    def kind(self) -> LegKind:
        return self.price_rule.kind

    @property
    def benchmarks(self) -> tuple[BenchmarkReference, ...]:
        return self.price_rule.benchmarks

    @property
    def converted(self) -> bool:
        """True if the price currency differs from the payment currency."""
        return self.price_rule.price_currency != self.payment_currency

    def periods(self, effective: date, termination: date, *, calendar=None,
                fixing_calendar=None) -> tuple[SwapLegPeriod, ...]:
        """This leg's periods between the swap's effective and termination dates.

        ``termination`` is the last day of the swap (inclusive). ``calendar``
        sets payment business days and ``fixing_calendar`` the expected fixing
        days. The volume schedule must cover exactly these periods.
        """
        financing = self.kind is LegKind.FINANCING
        rule = self.price_rule
        entries = self.schedule.periods(
            effective, termination, calendar=calendar, fixing_calendar=fixing_calendar,
            pricing_window=rule.fixing_window if rule.observed else None, determination=self._determination_date,
            day_count_convention=rule.day_count_convention if financing else None)
        starts = [e.calculation_start for e in entries]
        self.quantity_rule.check_periods(starts)
        if rule.fixed_schedule is not None:
            rule.fixed_schedule.check_periods(starts)
        volumes = [self.quantity_rule.resolve(e.calculation_start, e.calculation_end, calendar=calendar,
                                              boundary=self.schedule.day_boundary) for e in entries]
        return tuple(SwapLegPeriod(
            period_id=period_id_for(self.leg_id, e.index), leg_id=self.leg_id, index=e.index,
            accrual_start=e.calculation_start, accrual_end=e.calculation_end, payment_date=e.payment_date,
            determination_date=e.determination_date, fixing_start=e.pricing_start, fixing_end=e.pricing_end,
            quantity=volumes[e.index].total, quantity_unit=self.quantity_rule.unit,
            quantity_rate=volumes[e.index].rate, rate_basis=volumes[e.index].basis,
            rate_count=volumes[e.index].count, notional=volumes[e.index].notional,
            year_fraction=e.year_fraction, is_stub=e.is_stub,
            stub_position=e.stub_position, fixing_dates=e.fixing_dates,
            unadjusted_payment_date=e.unadjusted_payment_date, notice_date=e.notice_date, label=e.label,
            delivery_start=e.delivery_start, delivery_end=e.delivery_end, delivery_hours=e.delivery_hours,
            fixing_calendar=e.fixing_calendar)
            for e in entries)

    def _determination_date(self, start: date, end: date, fixing_end: date | None) -> date:
        """The first day the period's amount can be final: after its last fixing, and after the
        period ends if the quantity is only reported then. A fixed price on a known quantity is
        determined when the period starts."""
        candidates = [d for d in (fixing_end, None if self.quantity_rule.known_in_advance else end) if d]
        return max(candidates) if candidates else start

    def as_instrument_leg(self) -> InstrumentLeg:
        """The leg as a shared Base leg, so existing consumers read it without a special case."""
        quantity = self.quantity_rule
        return InstrumentLeg(
            leg_id=self.leg_id, role=f"{self.payer.value}_to_{self.receiver.value}",
            leg_type=_BASE_LEG_TYPE[self.kind], direction="pay", currency=str(self.payment_currency),
            quantity=InstrumentQuantity(quantity=quantity.quantity, unit=quantity.unit, basis="fixed",
                                        commodity_id=self.commodity.commodity_id if self.commodity else None)
            if quantity.kind is QuantityKind.CONSTANT and not self.kind is LegKind.FINANCING else None,
            parameters={"payer": self.payer.value, "receiver": self.receiver.value, "kind": self.kind.value,
                        "frequency": self.schedule.frequency_name,
                        "benchmarks": [b.benchmark_id for b in self.benchmarks],
                        "quantity_kind": quantity.kind.value, "price_currency": str(self.price_rule.price_currency)})


_BASE_LEG_TYPE = {LegKind.FIXED: "fixed_price", LegKind.FLOATING: "floating_price", LegKind.FORMULA: "composite",
                  LegKind.TOTAL_RETURN: "floating_price", LegKind.FINANCING: "financing"}


# ---------------------------------------------------------------------------------------- instrument


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapInstrument:
    """The agreed economic terms of one swap.

    ``termination_date`` is the swap's last day (inclusive). Exactly two
    party roles appear across the legs, and at least one leg runs each way:
    a swap exchanges payment streams. Each leg's periods are generated from its
    own schedule at construction, so an inconsistent volume schedule or a
    period outside the swap is refused before anything is booked.
    """

    instrument_type: ClassVar[InstrumentType] = InstrumentType.SWAP
    instrument_id: InstrumentId
    specification: SpecificationReference

    trade_date: date
    effective_date: date
    termination_date: date

    legs: tuple[SwapLeg, ...]
    settlement_terms: SwapSettlementTerms = field(default_factory=SwapSettlementTerms)
    conventions: SwapConventions = field(default_factory=SwapConventions)

    fees: tuple[SwapFee | PeriodicFee, ...] = ()
    features: tuple[SwapFeature, ...] = ()
    collateral_terms: CollateralTerms | None = None
    market_reference: MarketReference | None = None

    product_id: ProductId | None = None
    metadata: InstrumentMetadata | None = None
    version: InstrumentVersion | int = 1
    _periods: Mapping[LegId, tuple[SwapLegPeriod, ...]] = field(init=False, repr=False, compare=False)
    _base: BaseInstrument = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        if self.product_id is not None:
            object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "version", _version(self.version))
        if not isinstance(self.specification, SpecificationReference):
            raise InvalidSwapContractError("specification must be a SpecificationReference")
        if self.market_reference is not None and not isinstance(self.market_reference, MarketReference):
            raise InvalidSwapContractError("market_reference must be a MarketReference")
        for name in ("trade_date", "effective_date", "termination_date"):
            if type(getattr(self, name)) is not date:
                raise InvalidSwapContractError(f"{name} must be a date")
        if self.effective_date < self.trade_date:
            raise InvalidSwapContractError("A swap takes effect on or after its trade date")
        if self.termination_date < self.effective_date:
            raise InvalidSwapContractError("A swap terminates on or after its effective date")
        for name, kind in (("settlement_terms", SwapSettlementTerms), ("conventions", SwapConventions)):
            if not isinstance(getattr(self, name), kind):
                raise InvalidSwapContractError(f"{name} must be {kind.__name__}")
        self._check_legs()
        self._check_terms()
        periods = {leg.leg_id: leg.periods(self.effective_date, self.termination_date) for leg in self.legs}
        object.__setattr__(self, "_periods", MappingProxyType(periods))
        if self.features:  # checked against the generated periods (cancellation dates, per-period legs)
            from .features.application import check_features

            object.__setattr__(self, "features", check_features(self))
        object.__setattr__(self, "_base", self._build_base())

    def _check_legs(self) -> None:
        object.__setattr__(self, "legs", tuple(self.legs))
        if len(self.legs) < 2:
            raise InvalidSwapContractError("A swap exchanges at least two payment streams")
        if not all(isinstance(leg, SwapLeg) for leg in self.legs):
            raise InvalidSwapContractError("legs must be SwapLeg records")
        ids = [leg.leg_id for leg in self.legs]
        if len(set(ids)) != len(ids):
            raise InvalidSwapContractError("Two legs share one id")
        roles = {role for leg in self.legs for role in (leg.payer, leg.receiver)}
        if len(roles) != 2:
            raise InvalidSwapContractError(
                f"A swap is between two parties; the legs name {len(roles)} roles ({', '.join(sorted(roles))})")
        if len({leg.payer for leg in self.legs}) != 2:
            raise InvalidSwapContractError("Every leg is paid by the same party: nothing is exchanged")
        currencies = {str(c) for leg in self.legs for c in (leg.payment_currency, leg.price_rule.price_currency)}
        if not any(leg.price_rule.observed for leg in self.legs) and len(currencies) == 1:
            raise InvalidSwapContractError(
                "Every leg pays a fixed amount in one currency: the legs only offset, nothing is exchanged. "
                "Fixed-for-fixed is a cross-currency exchange")

    def _check_terms(self) -> None:
        roles = self.roles
        legs = {leg.leg_id: leg for leg in self.legs}
        settlement = self.settlement_terms
        for leg in self.legs:
            if leg.converted and settlement.fx_for(leg.price_rule.price_currency, leg.payment_currency) is None:
                raise InvalidSwapTermsError(
                    f"Leg {leg.leg_id} prices in {leg.price_rule.price_currency} and pays in "
                    f"{leg.payment_currency}; the settlement terms must say how it is converted")
            fx = settlement.fx_for(leg.price_rule.price_currency, leg.payment_currency) if leg.converted else None
            if fx is not None and fx.application is FxApplication.DAILY_FIXING:
                if leg.kind in (LegKind.FORMULA, LegKind.TOTAL_RETURN, LegKind.FINANCING):
                    raise InvalidSwapTermsError(f"Leg {leg.leg_id}: daily FX application converts the daily fixings "
                                                "of a floating leg; apply FX to the period amount")
                if leg.kind is LegKind.FLOATING and leg.price_rule.differential:
                    raise InvalidSwapTermsError(
                        f"Leg {leg.leg_id}: with daily FX the fixings are converted but the differential is not; "
                        "state the differential in the payment currency as a separate leg or use period FX")
            target = settlement.settlement_currency
            if target is not None and target != leg.payment_currency \
                    and settlement.fx_for(leg.payment_currency, target) is None:
                raise InvalidSwapTermsError(
                    f"Leg {leg.leg_id} pays {leg.payment_currency} but the swap settles in {target}; "
                    "state the conversion")
        object.__setattr__(self, "fees", tuple(self.fees))
        object.__setattr__(self, "features", tuple(self.features))
        for fee in self.fees:
            if not isinstance(fee, (SwapFee, PeriodicFee)):
                raise InvalidSwapTermsError("fees must be SwapFee or PeriodicFee records")
            if {fee.payer, fee.receiver} != roles:
                raise InvalidSwapTermsError(f"Fee {fee.fee_id} is not between the swap's two parties")
            if fee.leg_id is not None and fee.leg_id not in legs:
                raise InvalidSwapTermsError(f"Fee {fee.fee_id} names leg {fee.leg_id}, which the swap lacks")
            if isinstance(fee, PeriodicFee) and fee.rate_per_unit is not None \
                    and legs[fee.leg_id].kind is LegKind.FINANCING:
                raise InvalidSwapTermsError(f"Fee {fee.fee_id} charges per unit of a financing notional")
        if len({f.fee_id for f in self.fees}) != len(self.fees):
            raise InvalidSwapTermsError("Two fees share one id")
        for feature in self.features:
            if not isinstance(feature, SwapFeature):
                raise InvalidSwapTermsError("features must be SwapFeature records")
            unknown = [i for i in feature.leg_ids if i not in legs]
            if unknown:
                raise InvalidSwapTermsError(f"Feature {feature.feature_id} names unknown legs {unknown}")
            if feature.holder is not None and feature.holder not in roles:
                raise InvalidSwapTermsError(f"Feature {feature.feature_id} is held by a role outside the swap")
        if len({f.feature_id for f in self.features}) != len(self.features):
            raise InvalidSwapTermsError("Two features share one id")
        collateral = self.collateral_terms
        if collateral is not None:
            if not isinstance(collateral, CollateralTerms):
                raise InvalidSwapTermsError("collateral_terms must be CollateralTerms")
            if collateral.cleared != (self.conventions.clearing_house is not None):
                raise InvalidSwapTermsError("Collateral terms and conventions disagree on whether the swap is cleared")
        for exchange in settlement.principal_exchanges:
            if {exchange.payer, exchange.receiver} != roles:
                raise InvalidSwapTermsError(f"Principal exchange {exchange.exchange_id} is not between the swap's "
                                            "two parties")
        agent = self.conventions.calculation_agent
        if agent is not None and agent not in roles:
            raise InvalidSwapTermsError("The calculation agent is one of the swap's parties")
        from .pricing.common_pricing import averaged_benchmarks

        averaged = averaged_benchmarks(self)
        if len(averaged) > 1 and self.conventions.common_pricing is None:
            raise InvalidSwapTermsError(
                f"The swap averages {', '.join(averaged)}; state whether common pricing applies "
                "(conventions.common_pricing): the two rules give different averages from the same prices")

    # -- legs and periods ------------------------------------------------------------------------

    @property
    def roles(self) -> frozenset[PartyRole]:
        return frozenset(role for leg in self.legs for role in (leg.payer, leg.receiver))

    def leg(self, leg_id: LegId | str) -> SwapLeg:
        for leg in self.legs:
            if leg.leg_id == leg_id:
                return leg
        raise KeyError(f"Swap {self.instrument_id} has no leg {leg_id}")

    def periods(self, leg_id: LegId | str | None = None, *, calendar=None,
                fixing_calendar=None) -> tuple[SwapLegPeriod, ...]:
        """One leg's periods, or every leg's in leg order.

        ``calendar`` sets payment business days and ``fixing_calendar`` the
        expected fixing days; with neither, weekdays are used and the result
        is cached.
        """
        legs = self.legs if leg_id is None else (self.leg(leg_id),)
        if calendar is None and fixing_calendar is None:
            return tuple(p for leg in legs for p in self._periods[leg.leg_id])
        return tuple(p for leg in legs for p in leg.periods(self.effective_date, self.termination_date,
                                                             calendar=calendar, fixing_calendar=fixing_calendar))

    def payment_dates(self, *, calendar=None) -> tuple[date, ...]:
        """Every date on which some leg pays, in order."""
        return tuple(sorted({p.payment_date for p in self.periods(calendar=calendar)}))

    def _build_base(self) -> BaseInstrument:
        settlement, conventions = self.settlement_terms, self.conventions
        currencies = sorted({str(leg.payment_currency) for leg in self.legs})
        references = tuple(dict.fromkeys(r for r in (*conventions.references, settlement.convention_reference)
                                         if r is not None))
        terms = InstrumentTerms(
            effective_date=self.effective_date, maturity_date=self.termination_date,
            currency=str(settlement.settlement_currency) if settlement.settlement_currency
            else currencies[0] if len(currencies) == 1 else None,
            settlement_definition=SettlementDefinition(
                settlement_method=settlement.settlement_style.value,
                settlement_currency=str(settlement.settlement_currency) if settlement.settlement_currency else None,
                convention_reference=settlement.convention_reference),
            settlement=settlement, collateral=self.collateral_terms,
            legs=tuple(leg.as_instrument_leg() for leg in self.legs),
            calendar_references=conventions.calendars, convention_references=references,
            parameters={
                "trade_date": self.trade_date.isoformat(), "leg_structure": self.classification.leg_structure.value,
                "payment_method": settlement.payment_method.value, "currencies": currencies,
                "clearing": conventions.clearing.value,
                "agreement_id": conventions.agreement.agreement_id if conventions.agreement else None,
            },
        )
        return BaseInstrument(
            instrument_id=self.instrument_id, instrument_type=self.instrument_type, version=self.version,
            specification_reference=self.specification, product_id=self.product_id, terms=terms,
            metadata=self.metadata)

    # -- shared instrument interface -------------------------------------------------------------

    @property
    def specification_reference(self) -> SpecificationReference:
        return self.specification

    @property
    def base_instrument(self) -> BaseInstrument:
        return self._base

    @property
    def classification(self) -> SwapClassification:
        return classify_swap(self)

    def get_requirements(self, *, calendar=None) -> SwapRequirements:
        return requirements_for(self, calendar=calendar)

    # Public interface (generation.api). A swap alone only knows roles, so it has no cash flows.

    def required_observables(self, context, inputs=None):
        """Fixings, rates, FX and volumes the swap needs, each marked met or not at the cutoff."""
        from .generation.observables import required_observables
        return required_observables(self, context, inputs)

    def required_inputs(self, context, inputs=None):
        """Every requirement still unmet at the cutoff."""
        from .generation.observables import required_inputs
        return required_inputs(self, context, inputs)

    def generate_schedule(self, context, inputs=None):
        """Each leg's periods, fixing windows, payment dates, pinned contracts and shared payment dates."""
        from .generation.observables import generate_schedule
        return generate_schedule(self, context, inputs)

    def generate_lifecycle(self, context, inputs=None):
        """Contract and period states, occurred events and upcoming dated steps."""
        from .generation.lifecycle import generate_lifecycle
        return generate_lifecycle(self, context, inputs)

    def generate_payoffs(self, context, inputs=None):
        """Payoff definitions from the shared Payoffs engine, where one fits exactly."""
        from .generation.payoffs import generate_payoffs
        return generate_payoffs(self, context, inputs)

    def resolve(self, context, inputs=None):
        """The full resolution (``resolution.resolve_swap``)."""
        from .resolution.engine import resolve_swap
        return resolve_swap(self, context, inputs)


# ---------------------------------------------------------------------------------------- product


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapLegTemplate:
    """What a product fixes about one leg: its kind, frequency, benchmarks and payment currency.

    Anything left as None is chosen per swap.
    """

    leg_id: LegId
    kind: LegKind
    frequency: str | None = None
    benchmark_ids: tuple[str, ...] = ()
    payment_currency: CurrencyCode | None = None

    def __post_init__(self):
        object.__setattr__(self, "leg_id", LegId(self.leg_id))
        object.__setattr__(self, "kind", LegKind(self.kind))
        object.__setattr__(self, "benchmark_ids", tuple(self.benchmark_ids))
        if self.payment_currency is not None:
            object.__setattr__(self, "payment_currency", CurrencyCode(self.payment_currency))

    def check(self, leg: SwapLeg) -> None:
        problems = []
        if leg.kind is not self.kind:
            problems.append(f"kind {leg.kind.value}, not {self.kind.value}")
        if self.frequency is not None and leg.schedule.frequency_name != self.frequency:
            problems.append(f"frequency {leg.schedule.frequency_name}, not {self.frequency}")
        if self.benchmark_ids and tuple(b.benchmark_id for b in leg.benchmarks) != self.benchmark_ids:
            problems.append(f"benchmarks {[b.benchmark_id for b in leg.benchmarks]}, not {list(self.benchmark_ids)}")
        if self.payment_currency is not None and leg.payment_currency != self.payment_currency:
            problems.append(f"pays {leg.payment_currency}, not {self.payment_currency}")
        if problems:
            raise InvalidSwapContractError(f"Leg {leg.leg_id} does not match its product template: "
                                           + "; ".join(problems))


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapProduct:
    """A reusable swap template, such as a monthly Brent fixed-floating swap.

    The product fixes leg kinds, frequencies, benchmarks and conventions; each
    swap made from it chooses dates, quantities and prices.
    """

    product_id: ProductId
    specification: SpecificationReference
    leg_templates: tuple[SwapLegTemplate, ...]
    conventions: SwapConventions = field(default_factory=SwapConventions)
    settlement_terms: SwapSettlementTerms = field(default_factory=SwapSettlementTerms)
    market_reference: MarketReference | None = None
    description: str | None = None
    metadata: InstrumentMetadata | None = None  # provenance and identifiers; never changes the product's terms

    def __post_init__(self):
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "leg_templates", tuple(self.leg_templates))
        if len(self.leg_templates) < 2 or not all(isinstance(t, SwapLegTemplate) for t in self.leg_templates):
            raise InvalidSwapContractError("A swap product defines at least two SwapLegTemplate legs")
        if len({t.leg_id for t in self.leg_templates}) != len(self.leg_templates):
            raise InvalidSwapContractError("Two leg templates share one id")
        if not isinstance(self.specification, SpecificationReference):
            raise InvalidSwapContractError("specification must be a SpecificationReference")

    def create_instrument(self, *, instrument_id, trade_date: date, effective_date: date, termination_date: date,
                          legs: Iterable[SwapLeg], **terms) -> SwapInstrument:
        """A swap of this product. Its legs must match the product's templates one for one."""
        legs = tuple(legs)
        templates = {t.leg_id: t for t in self.leg_templates}
        if {leg.leg_id for leg in legs} != set(templates):
            raise InvalidSwapContractError(f"Product {self.product_id} has legs {sorted(templates)}; "
                                           f"got {sorted(leg.leg_id for leg in legs)}")
        for leg in legs:
            templates[leg.leg_id].check(leg)
        terms.setdefault("conventions", self.conventions)
        terms.setdefault("settlement_terms", self.settlement_terms)
        terms.setdefault("market_reference", self.market_reference)
        return SwapInstrument(instrument_id=instrument_id, specification=self.specification, trade_date=trade_date,
                              effective_date=effective_date, termination_date=termination_date, legs=legs,
                              product_id=self.product_id, **terms)


# ---------------------------------------------------------------------------------------- trade


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapTrade:
    """One execution of a swap: the real party behind each role, the agreement and the trade date.

    ``parties`` maps each of the swap's two roles to a party, and the two
    parties must differ. The agreement defaults to the one in the swap's
    conventions; a trade that names a different one is refused.
    """

    trade_id: TradeId
    instrument: SwapInstrument
    executed_at: datetime
    parties: Mapping[PartyRole, PartyReference]
    agreement: MasterAgreementReference | None = None
    cleared_with: PartyReference | None = None
    metadata: InstrumentMetadata | None = None

    def __post_init__(self):
        object.__setattr__(self, "trade_id", TradeId(self.trade_id))
        if not isinstance(self.instrument, SwapInstrument):
            raise InvalidSwapTradeError("A swap trade executes a SwapInstrument")
        if not isinstance(self.executed_at, datetime) or self.executed_at.utcoffset() is None:
            raise InvalidSwapTradeError("executed_at must be a timezone-aware datetime")
        if not isinstance(self.parties, Mapping):
            raise InvalidSwapTradeError("parties maps each role to a PartyReference")
        parties = {_role(role, "role", InvalidSwapTradeError): party for role, party in self.parties.items()}
        if not all(isinstance(p, PartyReference) for p in parties.values()):
            raise InvalidSwapTradeError("parties maps roles to PartyReference records")
        roles = self.instrument.roles
        if set(parties) != roles:
            raise InvalidSwapTradeError(f"Map exactly the swap's roles {sorted(roles)}; got {sorted(parties)}")
        if len({p.party_id for p in parties.values()}) != len(parties):
            raise InvalidSwapTradeError("The two sides of a swap are different parties")
        object.__setattr__(self, "parties", MappingProxyType(parties))
        agreed = self.instrument.conventions.agreement
        if self.agreement is None:
            object.__setattr__(self, "agreement", agreed)
        elif agreed is not None and self.agreement.agreement_id != agreed.agreement_id:
            raise InvalidSwapTradeError("The trade names a different agreement from the swap's conventions")
        clearing_house = self.instrument.conventions.clearing_house
        if self.cleared_with is not None and clearing_house is not None \
                and self.cleared_with.party_id != clearing_house.party_id:
            raise InvalidSwapTradeError("The trade is cleared with a different clearing house from the swap's")

    @property
    def trade_date(self) -> date:
        return self.instrument.trade_date

    def party(self, role: PartyRole | str) -> PartyReference:
        return self.parties[PartyRole(role)]

    def payer_of(self, leg_id: LegId | str) -> PartyReference:
        return self.parties[self.instrument.leg(leg_id).payer]

    def receiver_of(self, leg_id: LegId | str) -> PartyReference:
        return self.parties[self.instrument.leg(leg_id).receiver]

    # Public interface (generation.api): the trade maps roles to parties, so money flows from it.

    def generate_cashflows(self, context, inputs=None):
        """Payable net settlements and any termination payment between the trade's parties."""
        from .generation.cashflows import generate_cashflows
        return generate_cashflows(self, context, inputs)

    def generate_obligations(self, context, inputs=None):
        """Settlement obligations for every netting group payable at the cutoff."""
        from .generation.obligations import generate_obligations
        return generate_obligations(self, context, inputs)

    def generate_exposures(self, context, inputs=None, *, perspective=None):
        """Contractual exposures from one side: a role or one of the trade's party ids."""
        from .generation.exposures import generate_exposures
        return generate_exposures(self, context, inputs, perspective=perspective)

    def generate_all(self, context, inputs=None, *, perspective=None):
        """Cash flows, obligations and exposures from one resolution."""
        from .generation.cashflows import generate_trade_outputs
        return generate_trade_outputs(self, context, inputs, perspective=perspective)

    def resolve(self, context, inputs=None):
        """The full resolution of the trade (``resolution.resolve_swap``)."""
        from .resolution.engine import resolve_swap
        return resolve_swap(self, context, inputs)


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapPackage:
    """Several swaps agreed together. Each keeps its own identity, legs and settlement."""

    package_id: PackageId
    trades: tuple[SwapTrade, ...]
    agreed_at: datetime
    description: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "package_id", PackageId(self.package_id))
        object.__setattr__(self, "trades", tuple(self.trades))
        if len(self.trades) < 2 or not all(isinstance(t, SwapTrade) for t in self.trades):
            raise InvalidSwapPackageError("A package holds at least two SwapTrade records")
        if len({t.trade_id for t in self.trades}) != len(self.trades):
            raise InvalidSwapPackageError("Two trades in a package share one id")
        if len({t.instrument.instrument_id for t in self.trades}) != len(self.trades):
            raise InvalidSwapPackageError("A swap appears twice in one package")
        if not isinstance(self.agreed_at, datetime) or self.agreed_at.utcoffset() is None:
            raise InvalidSwapPackageError("agreed_at must be a timezone-aware datetime")

    def trade(self, trade_id: TradeId | str) -> SwapTrade:
        for trade in self.trades:
            if trade.trade_id == trade_id:
                return trade
        raise KeyError(f"Package {self.package_id} has no trade {trade_id}")
