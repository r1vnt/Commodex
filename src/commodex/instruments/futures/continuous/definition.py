"""The definition of a continuous price series.

A continuous series is an analytical construction joined from listed
contracts. It cannot be traded, held, margined or delivered, so neither the
definition nor the series built from it is an instrument: they deliberately
lack ``instrument_id``, ``instrument_type`` and ``get_terms`` and never
satisfy :class:`~commodex.instruments.base.protocols.InstrumentProtocol`.

The definition states everything that decides the numbers: product, how
contracts are selected (Calendar's
:class:`~commodex.core.calendar.rolling.types.ContractSelectionSpec`), when
and how they roll (Calendar's
:class:`~commodex.core.calendar.rolling.types.RollStrategySpec`), the price
field, the adjustment method and direction, which contract the roll date
belongs to, and a version. Changing any of these is a new version.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.rolling.enums import ContractSelectionType, RollTriggerType
from ....core.calendar.rolling.types import ContractSelectionSpec, RollStrategySpec
from ..exceptions import FuturesValidationError, UnsupportedFuturesTypeError
from ..identifiers import ProductId
from ..types import exact_decimal

__all__ = [
    "SUPPORTED_SELECTIONS",
    "SUPPORTED_TRIGGERS",
    "AdjustmentDirection",
    "AdjustmentMethod",
    "ContinuousSeriesDefinition",
    "MaturityBasis",
    "PriceField",
    "RollDateConvention",
    "RollWeighting",
]


class AdjustmentMethod(StrEnum):
    UNADJUSTED = "unadjusted"  # raw prices joined: price levels
    DIFFERENCE = "difference"  # roll gaps added: price changes in currency
    RATIO = "ratio"  # roll ratios multiplied: percentage returns


class AdjustmentDirection(StrEnum):
    BACKWARD = "backward"  # the latest contract is unchanged; history is rewritten at every roll
    FORWARD = "forward"  # the earliest contract is unchanged; history is only appended to


class RollDateConvention(StrEnum):
    """Which contract supplies the value on a roll date (and so which side the roll's adjustment falls on)."""

    NEW_CONTRACT = "new_contract"
    OLD_CONTRACT = "old_contract"


class RollWeighting(StrEnum):
    STEP = "step"  # switch contracts on the roll date
    WEIGHTED = "weighted"  # blend the two contracts over the roll window
    CONSTANT_MATURITY = "constant_maturity"  # weights chosen to hold a target maturity


class MaturityBasis(StrEnum):
    CALENDAR_DAYS = "calendar_days"
    BUSINESS_DAYS = "business_days"


class PriceField(StrEnum):
    SETTLEMENT = "settlement"  # daily settlement prices
    FINAL = "final"  # final settlement prices only


SUPPORTED_SELECTIONS = frozenset({
    ContractSelectionType.NEXT_LISTED_CONTRACT, ContractSelectionType.NEXT_ACTIVE_CONTRACT,
    ContractSelectionType.NTH_DEFERRED, ContractSelectionType.HIGHEST_VOLUME,
    ContractSelectionType.HIGHEST_OPEN_INTEREST, ContractSelectionType.MOST_LIQUID,
    ContractSelectionType.BENCHMARK_DESIGNATED, ContractSelectionType.NEAREST_TARGET_MATURITY,
})
SUPPORTED_TRIGGERS = frozenset({RollTriggerType.CONTRACT_EVENT, RollTriggerType.FIXED_DATE})


@dataclass(frozen=True, slots=True, kw_only=True)
class ContinuousSeriesDefinition:
    series_id: str
    product_id: ProductId
    version: str
    selection: ContractSelectionSpec
    roll_strategy: RollStrategySpec
    price_field: PriceField = PriceField.SETTLEMENT
    adjustment: AdjustmentMethod = AdjustmentMethod.UNADJUSTED
    direction: AdjustmentDirection = AdjustmentDirection.BACKWARD
    roll_date: RollDateConvention = RollDateConvention.NEW_CONTRACT
    weighting: RollWeighting = RollWeighting.STEP
    target_maturity_days: Decimal | None = None  # constant maturity only
    maturity_basis: MaturityBasis = MaturityBasis.CALENDAR_DAYS  # constant maturity: how days are counted
    maturity_anchor: str = "last_trade"  # constant maturity: the ContractDate maturity is measured to
    precision: int = 34  # significant digits for ratios, blend weights and proportional returns
    description: str = ""

    def __post_init__(self):
        for name in ("series_id", "version"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise FuturesValidationError(f"{name} is required")
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        for name, kind in (("price_field", PriceField), ("adjustment", AdjustmentMethod),
                           ("direction", AdjustmentDirection), ("roll_date", RollDateConvention),
                           ("weighting", RollWeighting), ("maturity_basis", MaturityBasis)):
            object.__setattr__(self, name, kind(getattr(self, name)))
        if not isinstance(self.selection, ContractSelectionSpec):
            raise FuturesValidationError("selection is a Calendar ContractSelectionSpec")
        if not isinstance(self.roll_strategy, RollStrategySpec):
            raise FuturesValidationError("roll_strategy is a Calendar RollStrategySpec")
        if self.selection.selection_type not in SUPPORTED_SELECTIONS:
            raise UnsupportedFuturesTypeError(f"Selection {self.selection.selection_type.value} is not supported "
                                              "for continuous series")
        if self.roll_strategy.trigger.trigger_type not in SUPPORTED_TRIGGERS:
            raise UnsupportedFuturesTypeError(f"Roll trigger {self.roll_strategy.trigger.trigger_type.value} is "
                                              "not supported for continuous series")
        cm = self.weighting is RollWeighting.CONSTANT_MATURITY
        if cm:
            target = self.target_maturity_days if self.target_maturity_days is not None else \
                self.selection.target_maturity
            if target is None:
                raise FuturesValidationError("A constant-maturity series states its target maturity in days")
            object.__setattr__(self, "target_maturity_days",
                               exact_decimal(target, "target_maturity_days", positive=True, allow_zero=False))
            if self.adjustment is not AdjustmentMethod.UNADJUSTED:
                raise FuturesValidationError("A constant-maturity series rolls continuously; it is not adjusted")
        elif self.target_maturity_days is not None:
            raise FuturesValidationError("target_maturity_days applies to constant-maturity series only")
        if (self.selection.selection_type is ContractSelectionType.NEAREST_TARGET_MATURITY) != cm:
            raise FuturesValidationError("Nearest-target-maturity selection and constant-maturity weighting go "
                                         "together")
        from ..expiry.dates import ContractDate

        object.__setattr__(self, "maturity_anchor", ContractDate(self.maturity_anchor).value)
        if type(self.precision) is not int or not 16 <= self.precision <= 100:
            raise FuturesValidationError("precision is a whole number of significant digits from 16 to 100")
        if self.weighting is RollWeighting.WEIGHTED and self.window_days < 1:
            raise FuturesValidationError("A weighted roll needs a window of at least one day")

    @property
    def window_days(self) -> int:
        """Business days over which a weighted roll moves from the old contract to the new one."""
        return self.roll_strategy.weight_profile.transfer_steps

    @property
    def strategy_reference(self) -> str:
        return f"{self.roll_strategy.strategy_id}@{self.roll_strategy.version}"

    @property
    def key(self) -> str:
        return f"{self.series_id}@{self.version}"
