"""Convenient construction of futures objects from validated shared terms.

Every method builds through the existing constructors, so a factory-built
object is exactly what those constructors produce, and anything they refuse
the factory refuses::

    product = FuturesFactory.product(kind="cash", product_id="BZ", ...)
    future = FuturesFactory.contract(product, maturity="2027-12", events={"FTD": ..., "LTD": ...})
    chain = FuturesFactory.chain(product, context=context, listings=listings, events_for=...)
    trade = FuturesFactory.trade(future, side="buy", contracts=10, price=price, account_id="A1",
                                 executed_at=when)
    FuturesFactory.calendar_spread(near, far)
    FuturesFactory.continuous(product, strategy=strategy, adjustment="difference")
    FuturesFactory.sector("energy.crude_oil", future, ...)

Nothing is defaulted that changes economics: a calendar spread without a
stated convention records that it uses the Commodex default (buy near,
sell deferred), so the choice is always visible.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from datetime import date, datetime

from ...core.calendar.lifecycle.enums import (
    ContractEventType,
    EventApplicability,
    EventResolutionStatus,
    LifecycleCompleteness,
    SettlementMethod,
)
from ...core.calendar.lifecycle.types import (
    ContractEvent,
    ContractLifecycle,
    ContractReference,
)
from ...core.calendar.rolling.types import ContractSelectionSpec
from ...core.calendar.types import YearMonth
from .base import FuturesInstrument, FuturesProduct, FuturesTrade
from .continuous.definition import ContinuousSeriesDefinition
from .contracts.average_price import average_price_product
from .contracts.cash_settled import cash_settled_product
from .contracts.daily_prompt import daily_prompt_product
from .contracts.delivery_period import delivery_period_product
from .contracts.differential import differential_product
from .contracts.physical import physical_product
from .enums import FinalSettlementStyle
from .exceptions import FuturesValidationError, UnsupportedFuturesTypeError
from .listing.chain import ChainEntry, FuturesChain, chain_from_listings
from .listing.series import ProductSeries
from .normalisation import parse_maturity
from .structures.calendar_spreads import calendar_spread

__all__ = ["DEFAULT_SPREAD_CONVENTION", "PRODUCT_KINDS", "FuturesFactory", "lifecycle_from_dates"]

PRODUCT_KINDS: Mapping[str, Callable[..., FuturesProduct]] = {
    "cash": cash_settled_product,
    "physical": physical_product,
    "average_price": average_price_product,
    "differential": differential_product,
    "delivery_period": delivery_period_product,
    "daily_prompt": daily_prompt_product,
}

DEFAULT_SPREAD_CONVENTION = "Commodex default convention: the spread buyer buys the near leg (not a venue rule)"


def lifecycle_from_dates(product: FuturesProduct, maturity, events: Mapping[str, date | tuple[date, ...]], *,
                         definition_version: str = "1", source: str = "supplied") -> ContractLifecycle:
    """A complete core contract lifecycle from supplied event dates (``{"FTD": date, "LTD": date, ...}``).

    A tuple of dates records several occurrences of one event (such as
    payment dates). Every event is marked confirmed with ``source`` as its
    rule id; nothing is derived.
    """
    contract_id = f"{product.product_id}-{maturity.name}"
    month = maturity.contract_month or YearMonth(maturity.start.year, maturity.start.month)
    method = SettlementMethod.CASH if product.settlement_terms.final_settlement is FinalSettlementStyle.CASH \
        else SettlementMethod.PHYSICAL
    occurrences = []
    for key, value in events.items():
        kind = ContractEventType(key)
        days = value if isinstance(value, tuple) else (value,)
        for index, day in enumerate(days):
            if type(day) is not date:
                raise FuturesValidationError(f"Event {key} is dated with a date")
            occurrences.append(ContractEvent(contract_id=contract_id, event_type=kind, occurrence_index=index,
                                             value=day, applicability=EventApplicability.REQUIRED,
                                             status=EventResolutionStatus.CONFIRMED, rule_id=f"{source}.{key}",
                                             rule_version=definition_version))
    return ContractLifecycle(
        contract=ContractReference(contract_id=contract_id, product_id=str(product.product_id), tenor=month),
        definition_version=definition_version, windows=(), settlement_method=method, as_of=None, recorded_as_of=None,
        registry_hash=source, completeness=LifecycleCompleteness.COMPLETE, events=tuple(occurrences))


def _trade_id(instrument, account_id, side, contracts, price, executed_at) -> str:
    text = "|".join(str(x) for x in (instrument.instrument_id, account_id, side, contracts, price,
                                     executed_at.isoformat()))
    return "T-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class FuturesFactory:
    """Validated construction of products, contracts, chains, trades, spreads, series and sector wrappers."""

    @staticmethod
    def product(*, kind: str = "cash", **terms) -> FuturesProduct:
        """A product built by the constructor for ``kind`` (one of ``PRODUCT_KINDS``)."""
        builder = PRODUCT_KINDS.get(kind)
        if builder is None:
            raise UnsupportedFuturesTypeError(f"Unknown product kind {kind!r}; use one of {sorted(PRODUCT_KINDS)}")
        return builder(**terms)

    @staticmethod
    def contract(product: FuturesProduct, *, maturity, lifecycle: ContractLifecycle | None = None,
                 events: Mapping[str, date | tuple[date, ...]] | None = None, context=None,
                 **overrides) -> FuturesInstrument:
        """One listed maturity. ``maturity`` is any spelling ``parse_maturity`` reads ("2027-12", "Z7", ...).

        Give the lifecycle, or the event dates to build one; one of them is
        required, because a contract's dates are never assumed.
        """
        parsed = parse_maturity(maturity, context=context, maturity_type=product.maturity_type)
        if (lifecycle is None) == (events is None):
            raise FuturesValidationError("Give either the lifecycle or its event dates")
        if lifecycle is None:
            lifecycle = lifecycle_from_dates(product, parsed, events)
        return product.create_instrument(maturity=parsed, lifecycle=lifecycle, **overrides)

    @staticmethod
    def chain(product: FuturesProduct, *, context, listings=None,
              events_for: Callable[[object], Mapping[str, date]] | None = None,
              include_projected: bool = True) -> FuturesChain:
        """The chain as known at ``context``'s cutoff.

        From the context's chain provider when it has one; otherwise from a
        core ``ListedContractSeries`` (``listings``) with each maturity's
        event dates from ``events_for(maturity)``. Later listings are left out.
        """
        day, cutoff = context.effective_at.date(), context.cutoff
        if listings is None:
            provider = getattr(context, "chain_provider", None)
            if provider is None:
                raise FuturesValidationError("Building a chain needs listings or a chain provider on the context")
            entries = tuple(e for e in provider.listed_contracts(str(product.product_id), known_at=cutoff)
                            if isinstance(e, ChainEntry) and (include_projected or not e.projected))
            return FuturesChain(product_id=str(product.product_id), reference_date=day, as_of=cutoff, entries=entries)
        if events_for is None:
            raise FuturesValidationError("Building a chain from listings needs each maturity's event dates")
        return chain_from_listings(ProductSeries(product=product, listings=listings), reference_date=day,
                                   lifecycle_for=lambda m: lifecycle_from_dates(product, m, events_for(m)),
                                   include_projected=include_projected, as_of=cutoff)

    @staticmethod
    def trade(future: FuturesInstrument, *, side: str, contracts: int, price, account_id: str,
              executed_at: datetime, trade_id: str | None = None, **terms) -> FuturesTrade:
        """One execution. Without ``trade_id`` a deterministic id is derived from the trade's own fields."""
        if not isinstance(executed_at, datetime) or executed_at.utcoffset() is None:
            raise FuturesValidationError("executed_at must be a timezone-aware datetime")
        trade_id = trade_id or _trade_id(future, account_id, side, contracts, price, executed_at)
        return FuturesTrade(trade_id=trade_id, instrument=future, account_id=account_id, side=side,
                            contracts=contracts, price=price, executed_at=executed_at, **terms)

    @staticmethod
    def calendar_spread(near: FuturesInstrument, far: FuturesInstrument, *, buyer_buys: str = "near",
                        source: str | None = None, structure_id: str | None = None, contracts: int = 1):
        """A calendar spread; the convention used is always recorded in ``source``."""
        source = source or DEFAULT_SPREAD_CONVENTION
        structure_id = structure_id or f"{near.instrument_id}/{far.instrument_id}"
        return calendar_spread(structure_id, near, far, buyer_buys=buyer_buys, source=source, contracts=contracts)

    @staticmethod
    def continuous(product: FuturesProduct | str, *, strategy, adjustment: str = "unadjusted",
                   series_id: str | None = None, version: str = "1",
                   selection: ContractSelectionSpec | None = None, **terms) -> ContinuousSeriesDefinition:
        """A continuous-series definition for ``product`` with the given roll strategy and adjustment."""
        product_id = str(product.product_id) if isinstance(product, FuturesProduct) else str(product)
        return ContinuousSeriesDefinition(series_id=series_id or f"{product_id}.C1.{adjustment}", product_id=product_id,
                                          version=version, selection=selection or ContractSelectionSpec(),
                                          roll_strategy=strategy, adjustment=adjustment, **terms)

    @staticmethod
    def sector(name: str, contract: FuturesInstrument, **terms):
        """The sector wrapper registered as ``name`` (``"energy.crude_oil"``, ``"metals.precious"``, ...)."""
        from .registry import sector_class

        return sector_class(name)(contract=contract, **terms)
