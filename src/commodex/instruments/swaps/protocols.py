"""The interfaces a swap exposes and the providers a swap resolution asks.

Two kinds of protocol live here:

* **Structural interfaces** that the package's own types satisfy, so other
  families (options for swaptions, a portfolio layer) can accept any swap-like
  object: :class:`SwapInstrumentProtocol`, :class:`SwapLegProtocol`,
  :class:`LegPriceRuleProtocol`, :class:`LegQuantityRuleProtocol` and
  :class:`SwapResolver`.
* **Providers** of external records. Every provider is asked for what was
  known at the cutoff (``known_at``) and must not return anything received
  later. Records supplied directly to a resolution always take priority, and
  every provider is optional: a missing one leaves its part unresolved.

``ElectionProvider`` is the shared protocol from ``base.protocols``; it is
re-exported here so swaps code has one place to import providers from.

The price and quantity rule protocols are named ``...Protocol`` because the
concrete ``LegPriceRule`` and ``LegQuantityRule`` classes already use the plain
names in ``swaps.types``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from ..base.protocols import ElectionProvider

__all__ = [
    "CalculationAgentProvider",
    "CollateralRecordProvider",
    "ElectionProvider",
    "FixingProvider",
    "LegPriceRuleProtocol",
    "LegQuantityRuleProtocol",
    "PinnedContractProvider",
    "SwapFixingProvider",
    "SwapHistoryProvider",
    "SwapInstrumentProtocol",
    "SwapLegProtocol",
    "SwapPaymentProvider",
    "SwapResolver",
    "TerminationAmountProvider",
    "VolumeProvider",
]


# ------------------------------------------------------------------------------------- interfaces


@runtime_checkable
class LegPriceRuleProtocol(Protocol):
    """How one leg's price is set for one period: its kind, currency and benchmark fixing windows.

    The amount itself is evaluated by ``legs.base.evaluate_period``, which
    dispatches on ``kind``; the rule only describes the price.
    """

    kind: Any
    price_currency: Any
    benchmarks: tuple

    def benchmark_windows(self, accrual_start: date, accrual_end: date) -> tuple: ...


@runtime_checkable
class LegQuantityRuleProtocol(Protocol):
    """The quantity one leg's price applies to in one period; None while it is unknown."""

    unit: str

    def quantity_for(self, period_start: date, period_end: date, *, calendar=None,
                     boundary=None) -> Decimal | None: ...


@runtime_checkable
class SwapLegProtocol(Protocol):
    """One payment stream: its roles, rules, currency and its own periods."""

    leg_id: Any
    payer: Any
    receiver: Any
    price_rule: Any
    quantity_rule: Any
    payment_currency: Any

    def periods(self, effective: date, termination: date, *, calendar=None,
                fixing_calendar=None) -> Sequence: ...


@runtime_checkable
class SwapInstrumentProtocol(Protocol):
    """The common swap interface: identity, dates, legs, periods and requirements."""

    instrument_id: Any
    effective_date: date
    termination_date: date
    legs: tuple

    def periods(self, leg_id=None, *, calendar=None, fixing_calendar=None) -> Sequence: ...

    def get_requirements(self, *, calendar=None) -> Any: ...


@runtime_checkable
class SwapResolver(Protocol):
    """Resolves a swap (or a version history of one) at a context's cutoff into a ``ResolvedSwap``."""

    def resolve(self, item, context, inputs=None) -> Any: ...


# --------------------------------------------------------------------------------------- providers


@runtime_checkable
class FixingProvider(Protocol):
    """Published prices for one benchmark and window, as ``pricing.disruption.PublishedFixing`` records.

    Every record carries its ``version``, ``published_at`` and ``received_at``,
    so a revision is a later version of the same day and a late publication is
    visible as such. Only records received by ``known_at`` may be returned;
    the engine drops any that were received later.
    """

    def published_fixings(self, benchmark_id: str, start: date, end: date, *,
                          known_at: datetime) -> Iterable: ...


SwapFixingProvider = FixingProvider  # the earlier name


@runtime_checkable
class PinnedContractProvider(Protocol):
    """The futures contract pinned to each fixing day of one leg period, as a ``PinnedSchedule``.

    ``start`` and ``end`` are the period's fixing window. Return the schedule
    version in force at ``known_at``, or None when the period is not priced off
    futures. A schedule is never built from an adjusted continuous series.
    """

    def pinned_schedule(self, instrument_id: str, leg_id: str, period_id: str, start: date, end: date, *,
                        known_at: datetime) -> Any: ...


@runtime_checkable
class VolumeProvider(Protocol):
    """Metered or reported production under a production key for ``[start, end]``; None while unreported.

    Contracted or forecast volume is not actual volume and must not be returned here.
    """

    def volume(self, production_key: str, start: date, end: date, *, known_at: datetime) -> Decimal | None: ...


@runtime_checkable
class CalculationAgentProvider(Protocol):
    """Prices the calculation agent determined for disrupted days of one benchmark, keyed by day.

    Asked only when the fallback sequence in force hands days to the
    calculation agent. Days with no determination yet are left out.
    """

    def determinations(self, instrument_id: str, benchmark_id: str, days: Sequence[date], *,
                       known_at: datetime) -> Mapping[date, Decimal]: ...


@runtime_checkable
class TerminationAmountProvider(Protocol):
    """A supplied closeout amount (``settlement.termination.CloseoutAmount``), or None while not determined."""

    def termination_amount(self, instrument_id: str, *, known_at: datetime) -> Any: ...


@runtime_checkable
class CollateralRecordProvider(Protocol):
    """Supplied exposure and collateral balance records for one swap. Margin models stay outside Swaps."""

    def collateral_records(self, instrument_id: str, *, known_at: datetime) -> Iterable: ...


@runtime_checkable
class SwapHistoryProvider(Protocol):
    """Each swap's version history: the original terms and every amendment recorded by ``known_at``."""

    def version_history(self, instrument_id: str, *, known_at: datetime) -> Any: ...


@runtime_checkable
class SwapPaymentProvider(Protocol):
    """Payments made on a swap (``settlement.determination.PaymentRecord``) and known by ``known_at``."""

    def payments(self, instrument_id: str, *, known_at: datetime) -> Iterable: ...
