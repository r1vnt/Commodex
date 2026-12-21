"""Individual generated and evaluated cashflow result container with full audit and diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..base import CashFlow
from ..currency.fx import FXConversionResult
from ..currency.rounding import RoundingAuditRecord
from ..projection.models import is_determined_obligation
from .diagnostics import CashFlowDiagnostics

__all__ = ("CashFlowResult",)


@dataclass(frozen=True, kw_only=True)
class CashFlowResult:
    """Immutable wrapper around an individual generated or evaluated :class:`CashFlow`."""

    cashflow: CashFlow
    source: str | None = None
    fx_conversion: FXConversionResult | None = None
    rounding_audits: tuple[RoundingAuditRecord, ...] = ()
    diagnostics: CashFlowDiagnostics = field(default_factory=CashFlowDiagnostics)

    def __post_init__(self) -> None:
        if not isinstance(self.cashflow, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(self.cashflow).__name__}")
        object.__setattr__(self, "rounding_audits", tuple(self.rounding_audits))
        if not isinstance(self.diagnostics, CashFlowDiagnostics):
            raise TypeError(f"Expected CashFlowDiagnostics, got {type(self.diagnostics).__name__}")

    @property
    def is_determined(self) -> bool:
        return is_determined_obligation(self.cashflow)

    @property
    def is_resolved(self) -> bool:
        return self.cashflow.amount.is_resolved

    @property
    def missing_inputs(self) -> tuple[str, ...]:
        return tuple(
            dict.fromkeys((*self.cashflow.amount.outstanding_inputs, *self.diagnostics.missing_inputs))
        )

    def to_record(self, *, as_strings: bool = False) -> dict[str, Any]:
        """Export this individual cashflow result as a plain Python dictionary."""
        cf = self.cashflow
        val = cf.amount.value
        signed = cf.signed_amount
        return {
            "cashflow_id": str(cf.cashflow_id),
            "instrument_id": str(cf.instrument_id),
            "cashflow_type": cf.cashflow_type.value,
            "category": cf.category.value,
            "economic_purpose": cf.economic_purpose.value if cf.economic_purpose else None,
            "currency": str(cf.currency),
            "direction": cf.direction.value,
            "certainty": cf.amount.certainty.value,
            "amount": (str(val) if (as_strings and val is not None) else val),
            "signed_amount": (str(signed) if (as_strings and signed is not None) else signed),
            "payment_date": cf.effective_payment_date.isoformat() if cf.effective_payment_date else None,
            "determination_date": cf.determination_date.isoformat() if cf.determination_date else None,
            "status": cf.status.value,
            "payer_id": cf.payer.party_id if cf.payer else None,
            "receiver_id": cf.receiver.party_id if cf.receiver else None,
            "obligation_id": str(cf.obligation_id) if cf.obligation_id else None,
            "leg_id": str(cf.leg_id) if cf.leg_id else None,
            "version": cf.version,
            "source": self.source,
            "is_determined": self.is_determined,
            "missing_inputs": self.missing_inputs,
        }
