"""Price references: which published price a floating leg settles against, and who publishes it.

A swap settles only against prices that were actually published: an
exchange settlement price, a price assessment or an index level. An adjusted
or continuous futures series was never published (its history is rewritten
at every roll), so it cannot settle a contract and is refused here.

Each reference names its publisher and, where known, the publication
calendar. That calendar decides the reference's fixing days, and for a
futures-based price it is the settlement calendar of the venue.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from ..exceptions import InvalidSwapPriceRuleError
from ..references import BenchmarkReference
from ..schedules.periods import calendar_identity

__all__ = ["PriceReference", "PriceSource", "publication_calendars"]


class PriceSource(StrEnum):
    """What kind of published price a reference is."""

    EXCHANGE_SETTLEMENT = "exchange_settlement"  # a listed contract's official settlement price
    PRICE_ASSESSMENT = "price_assessment"  # a reporting agency's assessed price
    INDEX = "index"  # a published index level
    FUTURES_CONTRACT = "futures_contract"  # a pinned futures contract's settlement price
    CONTINUOUS_SERIES = "continuous_series"  # an analytical series; never settles a contract


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceReference:
    """One published price a leg can settle against.

    ``publication_calendar`` is a calendar object (as accepted by the
    business-day functions); None means it is not supplied, and fixing days
    then fall back to the leg's fixing calendar.
    """

    benchmark: BenchmarkReference
    source: PriceSource
    publisher: str
    price_field: str = "settlement"
    publication_calendar: Any = None
    adjusted: bool = False
    correction_window_days: int | None = None  # how long after publication a correction still counts

    def __post_init__(self):
        if not isinstance(self.benchmark, BenchmarkReference):
            raise InvalidSwapPriceRuleError("A price reference refers to a BenchmarkReference")
        object.__setattr__(self, "source", PriceSource(self.source))
        if not isinstance(self.publisher, str) or not self.publisher.strip():
            raise InvalidSwapPriceRuleError("A price reference names its publisher")
        if not isinstance(self.price_field, str) or not self.price_field.strip():
            raise InvalidSwapPriceRuleError("price_field is a non-empty string")
        if not isinstance(self.adjusted, bool):
            raise InvalidSwapPriceRuleError("adjusted is a bool")
        if self.adjusted or self.source is PriceSource.CONTINUOUS_SERIES:
            raise InvalidSwapPriceRuleError(
                f"{self.benchmark.benchmark_id}: an adjusted or continuous series was never published and cannot "
                "settle a contract; refer to the published prices of each contract instead")
        window = self.correction_window_days
        if window is not None and (isinstance(window, bool) or not isinstance(window, int) or window < 0):
            raise InvalidSwapPriceRuleError("correction_window_days is a non-negative int")

    @property
    def benchmark_id(self) -> str:
        return self.benchmark.benchmark_id

    @property
    def calendar_name(self) -> str:
        """The publication calendar's identity, for audit records."""
        return calendar_identity(self.publication_calendar)


def publication_calendars(references: Iterable[PriceReference]) -> Mapping[str, Any]:
    """Each referenced benchmark's publication calendar, for ``LegInputs.benchmark_calendars``."""
    calendars: dict[str, Any] = {}
    for reference in references:
        if not isinstance(reference, PriceReference):
            raise InvalidSwapPriceRuleError("Pass PriceReference records")
        if reference.publication_calendar is None:
            continue
        known = calendars.get(reference.benchmark_id)
        if known is not None and known is not reference.publication_calendar:
            raise InvalidSwapPriceRuleError(f"Two publication calendars for {reference.benchmark_id}")
        calendars[reference.benchmark_id] = reference.publication_calendar
    return calendars
