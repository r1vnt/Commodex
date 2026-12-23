"""Structural interfaces for forward definitions, providers and evaluated outcomes (section 23.2).

Shared protocols are reused wherever their meaning is the same: delivery
records, nominations and measurements use the Spot providers (they are
structural, so one implementation serves both families), and observations,
calendars and conventions use the Base resolver protocols. Providers only
supply facts; none of them initiates a transaction.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from ..base.context import (
    CalendarResolverProtocol,
    ConventionResolverProtocol,
    ObservationProviderProtocol,
)
from ..base.protocols import InstrumentProtocol
from ..spot.protocols import (
    DeliveryRecordProvider,
    MeasurementProvider,
    NominationProvider,
)
from .identifiers import InstrumentId, TradeId
from .requirements import ForwardRequirements

if TYPE_CHECKING:
    from .base import ForwardInstrument, ForwardTrade, ResolvedForward
    from .context import ElectionDecisions, ForwardContext
    from .conventions import ForwardConventions
    from .exposure.common import ForwardExposure
    from .results.resolved_forward import ForwardResolution
    from .settlement.closeout import CloseoutAmount
    from .settlement.collateral import CollateralAgreementReference


# --------------------------------------------------------------------------- definitions


@runtime_checkable
class ForwardInstrumentProtocol(InstrumentProtocol, Protocol):
    def get_requirements(self) -> ForwardRequirements: ...


@runtime_checkable
class ForwardProductProtocol(Protocol):
    @property
    def product_id(self) -> str: ...

    def create_instrument(self, **terms) -> ForwardInstrument: ...


@runtime_checkable
class ForwardLegProtocol(Protocol):
    @property
    def leg_id(self) -> str: ...

    @property
    def contract(self) -> Any: ...


@runtime_checkable
class ForwardPricingProtocol(Protocol):
    @property
    def currency(self) -> str | None: ...

    @property
    def quotation_unit(self) -> str | None: ...

    @property
    def fixed_price(self) -> Decimal | None: ...

    @property
    def parameters(self) -> Mapping[str, Any]: ...


@runtime_checkable
class ForwardQuantityProtocol(Protocol):
    @property
    def quantity(self) -> Decimal | None: ...

    @property
    def unit(self) -> str: ...


@runtime_checkable
class ForwardDeliveryProtocol(Protocol):
    @property
    def delivery_start(self) -> date | None: ...

    @property
    def delivery_end(self) -> date | None: ...


@runtime_checkable
class ForwardFlexibilityProtocol(Protocol):
    @property
    def quantity_range(self) -> tuple[Decimal, Decimal] | None: ...

    @property
    def locations(self) -> tuple: ...

    @property
    def grades(self) -> tuple: ...


@runtime_checkable
class ForwardSettlementProtocol(Protocol):
    @property
    def settlement_method(self) -> Any: ...

    @property
    def settlement_currency(self) -> str | None: ...


# --------------------------------------------------------------------------- market data (valuation only)


@runtime_checkable
class ForwardCurveProvider(Protocol):
    """Comparable forward prices for valuation; contractual resolution never calls it."""

    def get_forward_price(self, key: Any, *, curve_id: str | None, context: ForwardContext) -> Decimal | None: ...


@runtime_checkable
class DiscountCurveProvider(Protocol):
    def get_discount_factor(self, curve_id: str | None, payment_date: date, *,
                            context: ForwardContext) -> Decimal | None: ...


@runtime_checkable
class FXForwardProvider(Protocol):
    def get_fx_forward(self, pair: str, *, curve_id: str | None, value_date: date,
                       context: ForwardContext) -> Decimal | None: ...


# --------------------------------------------------------------------------- providers


@runtime_checkable
class ForwardProvider(Protocol):
    def get_forward(self, instrument_id: InstrumentId, *, context: ForwardContext) -> ForwardInstrumentProtocol: ...


@runtime_checkable
class ForwardConventionProvider(Protocol):
    def get_conventions(self, instrument: ForwardInstrumentProtocol, *,
                        context: ForwardContext) -> ForwardConventions | None: ...


@runtime_checkable
class ForwardTradeProvider(Protocol):
    def get_trade(self, trade_id: TradeId, *, context: ForwardContext) -> ForwardTrade: ...


@runtime_checkable
class ForwardConfirmationProvider(Protocol):
    def get_confirmed_terms(self, instrument_id: InstrumentId, *,
                            context: ForwardContext) -> ForwardInstrumentProtocol | None: ...


@runtime_checkable
class ForwardResolver(Protocol):
    def resolve(self, instrument: Any, context: ForwardContext) -> ForwardResolution | ResolvedForward: ...


@runtime_checkable
class ForwardExposureProvider(Protocol):
    def get_exposures(self, item: Any, *, context: ForwardContext) -> tuple[ForwardExposure, ...]: ...


@runtime_checkable
class ElectionProvider(Protocol):
    """Supplies election decisions already made; it never chooses an optimal election."""

    def get_elections(self, instrument: ForwardInstrumentProtocol, *,
                      context: ForwardContext) -> ElectionDecisions | None: ...


@runtime_checkable
class CloseoutAmountProvider(Protocol):
    def get_closeout_amount(self, instrument_id: InstrumentId, *, context: ForwardContext) -> CloseoutAmount | None: ...


@runtime_checkable
class ClearingRecordProvider(Protocol):
    def get_clearing_record(self, instrument_id: InstrumentId, *,
                            context: ForwardContext) -> CollateralAgreementReference | None: ...


__all__ = [
    "CalendarResolverProtocol",
    "ClearingRecordProvider",
    "CloseoutAmountProvider",
    "ConventionResolverProtocol",
    "DeliveryRecordProvider",
    "DiscountCurveProvider",
    "ElectionProvider",
    "FXForwardProvider",
    "ForwardConfirmationProvider",
    "ForwardConventionProvider",
    "ForwardCurveProvider",
    "ForwardDeliveryProtocol",
    "ForwardExposureProvider",
    "ForwardFlexibilityProtocol",
    "ForwardInstrumentProtocol",
    "ForwardLegProtocol",
    "ForwardPricingProtocol",
    "ForwardProductProtocol",
    "ForwardProvider",
    "ForwardQuantityProtocol",
    "ForwardResolver",
    "ForwardSettlementProtocol",
    "ForwardTradeProvider",
    "MeasurementProvider",
    "NominationProvider",
    "ObservationProviderProtocol",
]
