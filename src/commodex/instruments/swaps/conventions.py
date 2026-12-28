"""Calendars, agreement, calculation agent, clearing and netting set of a swap.

Business days come from the shared calendar engine; the references here only
name which calendar each date family uses.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...core.calendar.enums import BusinessDayConvention
from ..base.parties import PartyRole
from .enums import ClearingStatus, CommonPricing
from .exceptions import InvalidSwapTermsError
from .identifiers import NettingSetId
from .references import (
    CalendarReference,
    ConventionReference,
    MasterAgreementReference,
    PartyReference,
)

__all__ = ["SwapConventions"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapConventions:
    """Who calculates, which calendars apply, and how the swap clears and nets.

    ``clearing_house`` set means the swap is cleared; a cleared swap names no
    bilateral netting set, because the clearing house nets it. A bilateral
    swap nets only within the ``netting_set`` of its ``agreement``.
    ``notice_timezone`` (an IANA name) is where election deadlines stated as
    dates are read when a feature does not state its own.
    """

    calculation_calendar: CalendarReference | None = None
    payment_calendar: CalendarReference | None = None
    fixing_calendar: CalendarReference | None = None
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    agreement: MasterAgreementReference | None = None
    calculation_agent: PartyRole | None = None
    netting_set: NettingSetId | None = None
    clearing_house: PartyReference | None = None
    common_pricing: CommonPricing | None = None  # required when the swap averages more than one benchmark
    references: tuple[ConventionReference, ...] = ()
    notice_timezone: str | None = None

    def __post_init__(self):
        for name in ("calculation_calendar", "payment_calendar", "fixing_calendar"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, CalendarReference):
                raise InvalidSwapTermsError(f"{name} must be a CalendarReference")
        object.__setattr__(self, "business_day_convention", BusinessDayConvention(self.business_day_convention))
        if self.agreement is not None and not isinstance(self.agreement, MasterAgreementReference):
            raise InvalidSwapTermsError("agreement must be a MasterAgreementReference")
        if self.calculation_agent is not None:
            try:
                object.__setattr__(self, "calculation_agent", PartyRole(self.calculation_agent))
            except ValueError as exc:
                raise InvalidSwapTermsError(f"calculation_agent {self.calculation_agent!r} is not a role") from exc
        if self.netting_set is not None:
            object.__setattr__(self, "netting_set", NettingSetId(self.netting_set))
        if self.clearing_house is not None and not isinstance(self.clearing_house, PartyReference):
            raise InvalidSwapTermsError("clearing_house must be a PartyReference")
        if self.clearing_house is not None and self.netting_set is not None:
            raise InvalidSwapTermsError("A cleared swap is netted by its clearing house, not a bilateral netting set")
        if self.netting_set is not None and self.agreement is None:
            raise InvalidSwapTermsError("A netting set belongs to an agreement; name the agreement")
        if self.common_pricing is not None:
            object.__setattr__(self, "common_pricing", CommonPricing(self.common_pricing))
        object.__setattr__(self, "references", tuple(self.references))
        if not all(isinstance(r, ConventionReference) for r in self.references):
            raise InvalidSwapTermsError("references holds ConventionReference records")
        if self.notice_timezone is not None:
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

            try:
                ZoneInfo(str(self.notice_timezone))
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise InvalidSwapTermsError(f"unknown notice time zone {self.notice_timezone!r}") from exc

    @property
    def clearing(self) -> ClearingStatus:
        return ClearingStatus.CLEARED if self.clearing_house is not None else ClearingStatus.BILATERAL

    @property
    def calendars(self) -> tuple[CalendarReference, ...]:
        return tuple(dict.fromkeys(c for c in (self.calculation_calendar, self.payment_calendar,
                                                self.fixing_calendar) if c is not None))
