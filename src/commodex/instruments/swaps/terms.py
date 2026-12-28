"""Validated settlement, currency, collateral, fee and feature terms of a swap.

These are contractual terms only. Collateral requirements, margin and the
value of optional features are supplied or calculated elsewhere: a swap
records the agreed thresholds and rights, not their outcome.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any

from ..base.parties import PartyRole
from .enums import (
    FeatureKind,
    FeeKind,
    FxApplication,
    FxConversionKind,
    NetRounding,
    PaymentMethod,
    PaymentTiming,
    SettlementStyle,
)
from .exceptions import InvalidSwapFeatureError, InvalidSwapTermsError
from .identifiers import CurrencyCode, FeatureId, FeeId, LegId
from .references import (
    ConventionReference,
    InstrumentReference,
    MasterAgreementReference,
)

__all__ = [
    "CollateralTerms",
    "PeriodicFee",
    "PrincipalExchange",
    "SwapFeature",
    "SwapFee",
    "SwapFxTerms",
    "SwapSettlementTerms",
]


def _amount(value, name: str, *, allow_negative: bool = False) -> Decimal:
    if isinstance(value, (bool, float)):
        raise InvalidSwapTermsError(f"{name} must be exact (Decimal, int or str)")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise InvalidSwapTermsError(f"{name} is not a number: {value!r}") from exc
    if not result.is_finite() or (result < 0 and not allow_negative):
        raise InvalidSwapTermsError(f"{name} must be finite{'' if allow_negative else ' and not negative'}")
    return result


def _role(value, name: str) -> PartyRole:
    try:
        return PartyRole(value)
    except ValueError as exc:
        raise InvalidSwapTermsError(f"{name} {value!r} is not a party role") from exc


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapFxTerms:
    """How a price quoted in one currency becomes a payment in another.

    ``QUANTO_FIXED`` uses ``fixed_rate`` for every period (a quanto);
    ``FLOATING_FIXING`` observes an FX fixing from ``fixing_source`` per
    period, ``fixing_offset_days`` business days before the payment date.
    ``fixed_rate`` is quoted as ``quote`` per one ``base``.

    ``application`` says where a floating fixing is applied to an averaged
    price: once to the period amount (the default), or to each daily fixing
    at that day's rate before averaging. A leg without daily fixings (a fixed
    price) always converts at the period fixing.
    """

    kind: FxConversionKind
    base: CurrencyCode
    quote: CurrencyCode
    fixed_rate: Decimal | None = None
    fixing_source: str | None = None
    fixing_offset_days: int = 2
    application: FxApplication = FxApplication.PERIOD_AVERAGE

    def __post_init__(self):
        object.__setattr__(self, "kind", FxConversionKind(self.kind))
        object.__setattr__(self, "application", FxApplication(self.application))
        if self.application is FxApplication.DAILY_FIXING and self.kind is not FxConversionKind.FLOATING_FIXING:
            raise InvalidSwapTermsError("Daily FX application observes a floating FX fixing each day")
        object.__setattr__(self, "base", CurrencyCode(self.base))
        object.__setattr__(self, "quote", CurrencyCode(self.quote))
        if self.base == self.quote:
            raise InvalidSwapTermsError("An FX conversion joins two different currencies")
        if self.kind is FxConversionKind.QUANTO_FIXED:
            if self.fixed_rate is None or self.fixing_source is not None:
                raise InvalidSwapTermsError("A quanto conversion states fixed_rate and no fixing source")
            object.__setattr__(self, "fixed_rate", _amount(self.fixed_rate, "fixed_rate"))
            if self.fixed_rate == 0:
                raise InvalidSwapTermsError("fixed_rate must be positive")
        else:
            if self.fixed_rate is not None or not self.fixing_source:
                raise InvalidSwapTermsError("A floating conversion names its fixing_source and no fixed rate")
        if isinstance(self.fixing_offset_days, bool) or not isinstance(self.fixing_offset_days, int) \
                or self.fixing_offset_days < 0:
            raise InvalidSwapTermsError("fixing_offset_days is a non-negative int")

    def converts(self, source: str, target: str) -> bool:
        """True if these terms convert between ``source`` and ``target`` (either direction)."""
        return {str(source), str(target)} == {str(self.base), str(self.quote)}


@dataclass(frozen=True, slots=True, kw_only=True)
class PrincipalExchange:
    """One explicit exchange of principal. Cross-currency commodity swaps exchange none unless stated."""

    exchange_id: str
    payer: PartyRole
    receiver: PartyRole
    amount: Decimal
    currency: CurrencyCode
    payment_date: date
    kind: str = "initial"  # "initial", "final" or "intermediate"

    def __post_init__(self):
        if not isinstance(self.exchange_id, str) or not self.exchange_id.strip():
            raise InvalidSwapTermsError("A principal exchange has an id")
        object.__setattr__(self, "payer", PartyRole(self.payer))
        object.__setattr__(self, "receiver", PartyRole(self.receiver))
        if self.payer is self.receiver:
            raise InvalidSwapTermsError("Principal is exchanged between two parties")
        object.__setattr__(self, "amount", _amount(self.amount, "amount"))
        if self.amount <= 0:
            raise InvalidSwapTermsError("A principal amount is positive")
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        if type(self.payment_date) is not date:
            raise InvalidSwapTermsError("payment_date must be a date")
        if self.kind not in ("initial", "final", "intermediate"):
            raise InvalidSwapTermsError('kind is "initial", "final" or "intermediate"')


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapSettlementTerms:
    """How the swap settles and pays.

    Net payment nets legs paying on the same date, in the same currency,
    between the same parties under the same agreement, and only once every
    leg in that group is resolved. A linked physical exchange names the
    separate physical instrument; the swap never becomes a physical contract.
    """

    settlement_style: SettlementStyle = SettlementStyle.CASH
    payment_method: PaymentMethod = PaymentMethod.NET
    payment_timing: PaymentTiming = PaymentTiming.IN_ARREARS
    settlement_currency: CurrencyCode | None = None  # None: each leg pays in its own payment currency
    fx: tuple[SwapFxTerms, ...] = ()
    linked_physical: tuple[InstrumentReference, ...] = ()
    deferred_to: date | None = None
    convention_reference: ConventionReference | None = None
    net_rounding: NetRounding = NetRounding.LEGS_THEN_NET  # see pricing.rounding: the order changes the net
    correction_window_days: int | None = None  # calendar days after payment a benchmark revision still applies
    principal_exchanges: tuple[PrincipalExchange, ...] = ()  # none unless the contract states them

    def __post_init__(self):
        object.__setattr__(self, "settlement_style", SettlementStyle(self.settlement_style))
        object.__setattr__(self, "net_rounding", NetRounding(self.net_rounding))
        window = self.correction_window_days
        if window is not None and (isinstance(window, bool) or not isinstance(window, int) or window < 0):
            raise InvalidSwapTermsError("correction_window_days is a non-negative int")
        object.__setattr__(self, "principal_exchanges", tuple(self.principal_exchanges))
        if not all(isinstance(p, PrincipalExchange) for p in self.principal_exchanges):
            raise InvalidSwapTermsError("principal_exchanges holds PrincipalExchange records")
        if len({p.exchange_id for p in self.principal_exchanges}) != len(self.principal_exchanges):
            raise InvalidSwapTermsError("Two principal exchanges share one id")
        object.__setattr__(self, "payment_method", PaymentMethod(self.payment_method))
        object.__setattr__(self, "payment_timing", PaymentTiming(self.payment_timing))
        if self.settlement_currency is not None:
            object.__setattr__(self, "settlement_currency", CurrencyCode(self.settlement_currency))
        fx = (self.fx,) if isinstance(self.fx, SwapFxTerms) else tuple(self.fx)
        if not all(isinstance(f, SwapFxTerms) for f in fx):
            raise InvalidSwapTermsError("fx holds SwapFxTerms records")
        pairs = [frozenset((str(f.base), str(f.quote))) for f in fx]
        if len(set(pairs)) != len(pairs):
            raise InvalidSwapTermsError("Two FX conversions for one currency pair")
        object.__setattr__(self, "fx", fx)
        object.__setattr__(self, "linked_physical", tuple(self.linked_physical))
        if not all(isinstance(r, InstrumentReference) for r in self.linked_physical):
            raise InvalidSwapTermsError("linked_physical holds InstrumentReference records")
        physical = self.settlement_style is not SettlementStyle.CASH
        if physical != bool(self.linked_physical):
            raise InvalidSwapTermsError("A hybrid or linked-physical swap names its physical exchange, "
                                        "and a cash swap names none")
        if (self.payment_timing is PaymentTiming.DEFERRED) != (self.deferred_to is not None):
            raise InvalidSwapTermsError("Deferred payment states deferred_to, and only deferred payment does")
        if self.deferred_to is not None and type(self.deferred_to) is not date:
            raise InvalidSwapTermsError("deferred_to must be a date")
        if self.convention_reference is not None and not isinstance(self.convention_reference, ConventionReference):
            raise InvalidSwapTermsError("convention_reference must be a ConventionReference")

    def fx_for(self, source: str, target: str) -> SwapFxTerms | None:
        """The conversion terms between two currencies, or None."""
        return next((f for f in self.fx if f.converts(source, target)), None)


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralTerms:
    """The agreed collateral arrangement. Requirements are supplied, never calculated here.

    Amounts are in ``currency``. ``cleared`` swaps post margin to the clearing
    house under its rules instead of these bilateral thresholds.
    """

    currency: CurrencyCode
    agreement: MasterAgreementReference | None = None
    cleared: bool = False
    threshold: Decimal | None = None
    minimum_transfer: Decimal | None = None
    independent_amount: Decimal | None = None
    rounding: Decimal | None = None
    eligible_collateral: tuple[str, ...] = ()
    convention_references: tuple[ConventionReference, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        for name in ("threshold", "minimum_transfer", "independent_amount", "rounding"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _amount(value, name))
        if not isinstance(self.cleared, bool):
            raise InvalidSwapTermsError("cleared must be a bool")
        if self.cleared and (self.threshold is not None or self.minimum_transfer is not None):
            raise InvalidSwapTermsError("A cleared swap follows the clearing house's margin rules, "
                                        "not bilateral thresholds")
        if not self.cleared and self.agreement is None:
            raise InvalidSwapTermsError("Bilateral collateral names the agreement it is posted under")
        if self.agreement is not None and not isinstance(self.agreement, MasterAgreementReference):
            raise InvalidSwapTermsError("agreement must be a MasterAgreementReference")
        object.__setattr__(self, "eligible_collateral", tuple(self.eligible_collateral))
        object.__setattr__(self, "convention_references", tuple(self.convention_references))
        if not all(isinstance(r, ConventionReference) for r in self.convention_references):
            raise InvalidSwapTermsError("convention_references holds ConventionReference records")


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapFee:
    """A fee paid between the swap's parties: upfront, brokerage, clearing, amendment or termination."""

    fee_id: FeeId
    kind: FeeKind
    payer: PartyRole
    receiver: PartyRole
    amount: Decimal
    currency: CurrencyCode
    payment_date: date
    leg_id: LegId | None = None
    description: str | None = None  # e.g. the agreed and market prices behind an off-market upfront

    def __post_init__(self):
        object.__setattr__(self, "fee_id", FeeId(self.fee_id))
        object.__setattr__(self, "kind", FeeKind(self.kind))
        object.__setattr__(self, "payer", _role(self.payer, "payer"))
        object.__setattr__(self, "receiver", _role(self.receiver, "receiver"))
        if self.payer is self.receiver:
            raise InvalidSwapTermsError("A fee is paid from one party to another")
        object.__setattr__(self, "amount", _amount(self.amount, "amount"))
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        if type(self.payment_date) is not date:
            raise InvalidSwapTermsError("payment_date must be a date")
        if self.leg_id is not None:
            object.__setattr__(self, "leg_id", LegId(self.leg_id))


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodicFee:
    """A fee paid every period of one leg: a fixed ``amount_per_period``, or ``rate_per_unit`` of that
    leg's period quantity (a per-barrel brokerage fee, say). It is paid on each period's payment date."""

    fee_id: FeeId
    payer: PartyRole
    receiver: PartyRole
    currency: CurrencyCode
    leg_id: LegId
    amount_per_period: Decimal | None = None
    rate_per_unit: Decimal | None = None
    kind: FeeKind = FeeKind.OTHER

    def __post_init__(self):
        object.__setattr__(self, "fee_id", FeeId(self.fee_id))
        object.__setattr__(self, "kind", FeeKind(self.kind))
        object.__setattr__(self, "payer", _role(self.payer, "payer"))
        object.__setattr__(self, "receiver", _role(self.receiver, "receiver"))
        if self.payer is self.receiver:
            raise InvalidSwapTermsError("A fee is paid from one party to another")
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        object.__setattr__(self, "leg_id", LegId(self.leg_id))
        if (self.amount_per_period is None) == (self.rate_per_unit is None):
            raise InvalidSwapTermsError("A periodic fee states amount_per_period or rate_per_unit")
        for name in ("amount_per_period", "rate_per_unit"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _amount(getattr(self, name), name))
        if self.kind in (FeeKind.UPFRONT, FeeKind.TERMINATION):
            raise InvalidSwapTermsError(f"A {self.kind.value} fee is paid once; use SwapFee")


#: Terms each feature must state.
_FEATURE_TERMS: dict[FeatureKind, tuple[tuple[str, ...], str]] = {
    FeatureKind.BOUNDED: (("cap", "floor"), "a cap or a floor"),
    FeatureKind.EXTENDIBLE: (("extension_date",), "the extension date"),
    FeatureKind.CANCELLABLE: (("exercise_dates",), "the dates it can be cancelled on"),
    FeatureKind.VOLUME_RIGHTS: (("minimum", "maximum"), "a minimum or maximum quantity"),
    FeatureKind.PARTICIPATION: (("participation_rate",), "the participation rate"),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapFeature:
    """An optional or conditional feature: the contractual right, not its value.

    ``holder`` is the role entitled to exercise it (None for an automatic
    feature such as a cap). ``terms`` holds the feature's parameters and must
    state what its kind needs.
    """

    feature_id: FeatureId
    kind: FeatureKind
    leg_ids: tuple[LegId, ...] = ()
    holder: PartyRole | None = None
    terms: Mapping[str, Any] = field(default_factory=dict)
    description: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "feature_id", FeatureId(self.feature_id))
        object.__setattr__(self, "kind", FeatureKind(self.kind))
        object.__setattr__(self, "leg_ids", tuple(LegId(i) for i in self.leg_ids))
        if self.holder is not None:
            try:
                object.__setattr__(self, "holder", PartyRole(self.holder))
            except ValueError as exc:
                raise InvalidSwapFeatureError(f"holder {self.holder!r} is not a party role") from exc
        if not isinstance(self.terms, Mapping):
            raise InvalidSwapFeatureError("terms must be a mapping")
        object.__setattr__(self, "terms", MappingProxyType(dict(self.terms)))
        names, what = _FEATURE_TERMS[self.kind]
        if not any(self.terms.get(n) is not None for n in names):
            raise InvalidSwapFeatureError(f"A {self.kind.value} feature states {what}")
        if self.kind in (FeatureKind.EXTENDIBLE, FeatureKind.CANCELLABLE, FeatureKind.VOLUME_RIGHTS) \
                and self.holder is None:
            raise InvalidSwapFeatureError(f"A {self.kind.value} right names the party that holds it")
        self._check_kind_terms()

    def _check_kind_terms(self) -> None:
        """The kind's own terms are readable now, not first when the feature is applied."""
        from datetime import date as _date

        from .features.bounds import bounds_of
        from .features.cancellation import RUNNING_PERIOD
        from .features.extension import EXTENSION_BASES, extended_termination
        from .features.participation import participation_of

        if self.kind is FeatureKind.BOUNDED:
            bounds_of(self)
        elif self.kind is FeatureKind.PARTICIPATION:
            participation_of(self, fixed_price=0)  # rate, side and a stated reference; "fixed_price" is checked
            #                                       against the swap
        elif self.kind is FeatureKind.EXTENDIBLE:
            extended_termination(self, _date.min)
            basis = self.terms.get("extension_basis")
            if basis is not None and basis not in EXTENSION_BASES:
                raise InvalidSwapFeatureError(f"{self.feature_id}: extension_basis is one of "
                                              f"{', '.join(EXTENSION_BASES)}, not {basis!r}")
        if self.holder is not None and ("notice_timezone" in self.terms or "notice_time" in self.terms):
            from .features.elections import notice_deadline

            notice_deadline(self)  # an unknown zone or an unreadable time is refused now, not at exercise
        if self.kind is FeatureKind.CANCELLABLE:
            rule = self.terms.get("running_period")
            if rule is not None and rule not in RUNNING_PERIOD:
                raise InvalidSwapFeatureError(f"{self.feature_id}: running_period is one of "
                                              f"{', '.join(RUNNING_PERIOD)}, not {rule!r}")

    @property
    def needs_election(self) -> bool:
        """True if a party must elect to use it (a cap or participation applies automatically)."""
        return self.holder is not None
