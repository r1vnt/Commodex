"""The prices, notices and records each listed contract needs.

Requirements are derived from the contract's terms and lifecycle: what must
be observed or received, and by when. They describe needs; nothing here
fetches data. A requirement whose date is not in the lifecycle is still listed,
with no due date, so a missing lifecycle event is visible rather than silent.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ...core.calendar.lifecycle.enums import ContractEventType
from .enums import DeliveryStyle, FinalPriceSource, FinalSettlementStyle

__all__ = ["FuturesRequirement", "FuturesRequirements", "RequirementKind", "requirements_for"]


class RequirementKind(StrEnum):
    PRICE = "price"  # an observed price (daily settlement, final price, index fixing)
    NOTICE = "notice"  # a lifecycle notice (first notice, intention, assignment)
    RECORD = "record"  # an external record (clearing statement, delivery or registry record)


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesRequirement:
    requirement_id: str
    kind: RequirementKind
    description: str
    due: date | None = None
    recurring: bool = False  # needed every trading day rather than once
    observable_id: str | None = None
    event_type: ContractEventType | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesRequirements:
    instrument_id: str
    items: tuple[FuturesRequirement, ...]

    def of_kind(self, kind: RequirementKind) -> tuple[FuturesRequirement, ...]:
        return tuple(r for r in self.items if r.kind is RequirementKind(kind))

    def due_by(self, day: date) -> tuple[FuturesRequirement, ...]:
        return tuple(r for r in self.items if r.due is not None and r.due <= day)

    @property
    def undated(self) -> tuple[FuturesRequirement, ...]:
        """One-off requirements whose date the lifecycle does not give."""
        return tuple(r for r in self.items if r.due is None and not r.recurring)


def requirements_for(instrument) -> FuturesRequirements:
    """Everything a :class:`~.base.FuturesInstrument` needs from outside, with due dates from its lifecycle."""
    iid = str(instrument.instrument_id)
    settlement = instrument.settlement_terms
    final = settlement.final_price
    on = instrument.event_date
    items = [
        FuturesRequirement(requirement_id=f"{iid}:daily_settlement", kind=RequirementKind.PRICE, recurring=True,
                           description="daily settlement price for each trading day",
                           observable_id=f"{iid}:settlement"),
        FuturesRequirement(requirement_id=f"{iid}:clearing_statement", kind=RequirementKind.RECORD, recurring=True,
                           description="clearing statement of positions and variation for each trading day"),
    ]
    final_due = on(ContractEventType.FSD) or on(ContractEventType.LTD)
    if final.source is FinalPriceSource.PERIOD_AVERAGE:
        items.append(FuturesRequirement(
            requirement_id=f"{iid}:final_average", kind=RequirementKind.PRICE, due=final.window_end,
            description=f"{final.observable_id} on every pricing day from {final.window_start} to {final.window_end}",
            observable_id=final.observable_id))
    else:
        items.append(FuturesRequirement(
            requirement_id=f"{iid}:final_price", kind=RequirementKind.PRICE, due=final_due,
            description=f"final settlement price ({final.source.value})",
            observable_id=final.observable_id or f"{iid}:settlement"))
    if settlement.final_settlement is not FinalSettlementStyle.CASH:
        for kind, text in ((ContractEventType.FND, "first notice day"),
                           (ContractEventType.DEL_INTENT, "delivery intentions"),
                           (ContractEventType.DEL_ASSIGN, "delivery assignment")):
            items.append(FuturesRequirement(requirement_id=f"{iid}:{kind.value.lower()}", kind=RequirementKind.NOTICE,
                                            due=on(kind), description=text, event_type=kind))
        style = instrument.delivery_terms.delivery_style if instrument.delivery_terms else None
        record = {DeliveryStyle.WARRANT_TRANSFER: "warrant transfer record",
                  DeliveryStyle.REGISTRY_TRANSFER: "registry transfer record"}.get(style, "delivery record")
        items.append(FuturesRequirement(requirement_id=f"{iid}:delivery_record", kind=RequirementKind.RECORD,
                                        due=on(ContractEventType.LDD) or on(ContractEventType.DEL_END),
                                        description=record))
    if settlement.final_settlement is FinalSettlementStyle.ELECTIVE:
        items.append(FuturesRequirement(requirement_id=f"{iid}:election", kind=RequirementKind.NOTICE,
                                        due=on(ContractEventType.EXD) or on(ContractEventType.LTD),
                                        description=f"settlement election (default {settlement.elective_default})"))
    return FuturesRequirements(instrument_id=iid, items=tuple(items))
