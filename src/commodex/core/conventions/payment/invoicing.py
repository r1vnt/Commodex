"""Commercial invoicing timing and dispute-handling payment conventions."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import InvoiceIssuanceTrigger

__all__ = ["InvoicingConvention"]


def _exact_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


@dataclass(frozen=True, slots=True)
class InvoicingConvention:
    """Contractual rules governing commercial invoice issuance and invoice disputes."""

    issuance_trigger: InvoiceIssuanceTrigger | str = InvoiceIssuanceTrigger.ON_DELIVERY
    issuance_lag_days: int = 0
    allow_provisional_invoice: bool = False
    allow_electronic_invoice: bool = True
    dispute_notice_days: int | None = None
    pay_undisputed_portion: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "issuance_trigger", InvoiceIssuanceTrigger(self.issuance_trigger))
        _exact_int(self.issuance_lag_days, "issuance_lag_days")
        for attr in (
            "allow_provisional_invoice",
            "allow_electronic_invoice",
            "pay_undisputed_portion",
        ):
            if type(getattr(self, attr)) is not bool:
                raise TypeError(f"{attr} must be a bool")
        if self.dispute_notice_days is not None:
            _exact_int(self.dispute_notice_days, "dispute_notice_days")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
