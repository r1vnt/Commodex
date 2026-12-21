"""Despatch cashflow calculations for laytime saved: ``C_despatch = max(T_allowed - T_used, 0) * R_despatch``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .demurrage import PortLaytimeUsage

__all__ = (
    "DespatchSpec",
    "DespatchResult",
    "build_despatch_cashflow",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DespatchSpec:
    """Despatch credit specification (owner pays charterer for qualifying laytime saved)."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    charterer: PartyReference
    owner: PartyReference
    payment_date: date | None
    despatch_rate: Decimal | None = None
    demurrage_rate: Decimal | None = None
    despatch_to_demurrage_ratio: Decimal = Decimal("0.5")
    time_unit: str = "days"
    time_used: Decimal | None = None
    time_allowed: Decimal | None = None
    port_laytimes: Sequence[PortLaytimeUsage] = ()
    reversible_laytime: bool = True
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        if self.despatch_rate is None and self.demurrage_rate is None:
            raise ValueError("DespatchSpec requires either despatch_rate or demurrage_rate")
        if self.despatch_rate is not None:
            dr = _exact_decimal(self.despatch_rate, "despatch_rate")
            if dr < Decimal("0"):
                raise ValueError("despatch_rate must be >= 0")
            object.__setattr__(self, "despatch_rate", dr)
        if self.demurrage_rate is not None:
            dmr = _exact_decimal(self.demurrage_rate, "demurrage_rate")
            if dmr < Decimal("0"):
                raise ValueError("demurrage_rate must be >= 0")
            object.__setattr__(self, "demurrage_rate", dmr)
        ratio = _exact_decimal(self.despatch_to_demurrage_ratio, "despatch_to_demurrage_ratio")
        if ratio < Decimal("0"):
            raise ValueError("despatch_to_demurrage_ratio must be >= 0")
        object.__setattr__(self, "despatch_to_demurrage_ratio", ratio)
        object.__setattr__(self, "time_unit", _text(self.time_unit, "time_unit"))

        has_scalar = self.time_used is not None and self.time_allowed is not None
        ports = tuple(self.port_laytimes)
        if has_scalar == bool(ports):
            raise ValueError("DespatchSpec requires either (time_used and time_allowed) OR port_laytimes")
        if has_scalar:
            object.__setattr__(self, "time_used", _exact_decimal(self.time_used, "time_used"))
            object.__setattr__(self, "time_allowed", _exact_decimal(self.time_allowed, "time_allowed"))
        object.__setattr__(self, "port_laytimes", ports)

    @property
    def effective_despatch_rate(self) -> Decimal:
        if self.despatch_rate is not None:
            return self.despatch_rate
        assert self.demurrage_rate is not None
        return self.demurrage_rate * self.despatch_to_demurrage_ratio


@dataclass(frozen=True, slots=True, kw_only=True)
class DespatchResult:
    """Despatch calculation summary and generated immutable cashflow."""

    time_saved: Decimal
    effective_despatch_rate: Decimal
    cashflow: CashFlow


def build_despatch_cashflow(
    spec: DespatchSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> DespatchResult:
    """Compute ``C_despatch = max(T_allowed - T_used, 0) * R_despatch`` (owner pays charterer)."""
    if not isinstance(spec, DespatchSpec):
        raise TypeError(f"Expected DespatchSpec, got {type(spec).__name__}")

    if spec.port_laytimes:
        if spec.reversible_laytime:
            total_used = sum((p.time_used for p in spec.port_laytimes), Decimal("0"))
            total_allowed = sum((p.time_allowed for p in spec.port_laytimes), Decimal("0"))
            saved = max(total_allowed - total_used, Decimal("0"))
        else:
            saved = sum((max(p.time_allowed - p.time_used, Decimal("0")) for p in spec.port_laytimes), Decimal("0"))
    else:
        assert spec.time_used is not None and spec.time_allowed is not None
        saved = max(spec.time_allowed - spec.time_used, Decimal("0"))

    rate = spec.effective_despatch_rate
    amount = saved * rate
    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "time_saved": str(saved),
            "laytime_unit": spec.time_unit,
            "effective_despatch_rate": str(rate),
        },
    )
    cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=spec.cashflow_id,
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.owner,
            receiver=spec.charterer,
            payment_date=spec.payment_date,
            determination_date=spec.determination_date,
            fixed_amount=amount,
            cashflow_type=CashFlowType.DESPATCH,
            economic_purpose=EconomicPurpose.COMPENSATION,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.charterer,
    )
    return DespatchResult(time_saved=saved, effective_despatch_rate=rate, cashflow=cf)
