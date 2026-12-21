"""Demurrage cashflow calculations for exceeding permitted laytime: ``C_demurrage = max(T_used - T_allowed, 0) * R``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, LocationId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .freight_charges import CostShareAllocation

__all__ = (
    "PortLaytimeUsage",
    "DemurrageSpec",
    "DemurrageResult",
    "build_demurrage_cashflows",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PortLaytimeUsage:
    """Supplied qualifying laytime used and allowed at a single loading or discharge port."""

    port_location_id: LocationId | str
    time_used: Decimal
    time_allowed: Decimal
    time_unit: str = "days"

    def __post_init__(self) -> None:
        object.__setattr__(self, "port_location_id", LocationId(str(self.port_location_id)))
        tu = _exact_decimal(self.time_used, "time_used")
        ta = _exact_decimal(self.time_allowed, "time_allowed")
        if tu < Decimal("0") or ta < Decimal("0"):
            raise ValueError("time_used and time_allowed must be >= 0")
        object.__setattr__(self, "time_used", tu)
        object.__setattr__(self, "time_allowed", ta)
        object.__setattr__(self, "time_unit", _text(self.time_unit, "time_unit"))


@dataclass(frozen=True, slots=True, kw_only=True)
class DemurrageSpec:
    """Demurrage charge specification supporting single-port, multi-port reversible/non-reversible, and shared costs."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    charterer: PartyReference
    owner: PartyReference
    payment_date: date | None
    demurrage_rate: Decimal
    time_unit: str = "days"
    time_used: Decimal | None = None
    time_allowed: Decimal | None = None
    port_laytimes: Sequence[PortLaytimeUsage] = ()
    reversible_laytime: bool = True
    shared_allocations: Sequence[CostShareAllocation] = ()
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        r = _exact_decimal(self.demurrage_rate, "demurrage_rate")
        if r < Decimal("0"):
            raise ValueError("demurrage_rate must be >= 0")
        object.__setattr__(self, "demurrage_rate", r)
        object.__setattr__(self, "time_unit", _text(self.time_unit, "time_unit"))

        has_scalar = self.time_used is not None and self.time_allowed is not None
        ports = tuple(self.port_laytimes)
        if has_scalar == bool(ports):
            raise ValueError("DemurrageSpec requires either (time_used and time_allowed) OR port_laytimes")
        if has_scalar:
            tu = _exact_decimal(self.time_used, "time_used")
            ta = _exact_decimal(self.time_allowed, "time_allowed")
            if tu < Decimal("0") or ta < Decimal("0"):
                raise ValueError("time_used and time_allowed must be >= 0")
            object.__setattr__(self, "time_used", tu)
            object.__setattr__(self, "time_allowed", ta)
        object.__setattr__(self, "port_laytimes", ports)
        allocs = tuple(self.shared_allocations)
        if allocs:
            if abs(sum((a.share_fraction for a in allocs), Decimal("0")) - Decimal("1")) > Decimal("1e-9"):
                raise ValueError("shared_allocations must sum to 1")
        object.__setattr__(self, "shared_allocations", allocs)


@dataclass(frozen=True, slots=True, kw_only=True)
class DemurrageResult:
    """Demurrage calculation summary and generated immutable cashflow(s)."""

    excess_laytime: Decimal
    total_demurrage_amount: Decimal
    cashflows: tuple[CashFlow, ...]


def build_demurrage_cashflows(
    spec: DemurrageSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> DemurrageResult:
    """Compute ``C_demurrage = max(T_used - T_allowed, 0) * R`` from supplied qualifying laytime."""
    if not isinstance(spec, DemurrageSpec):
        raise TypeError(f"Expected DemurrageSpec, got {type(spec).__name__}")

    if spec.port_laytimes:
        if spec.reversible_laytime:
            total_used = sum((p.time_used for p in spec.port_laytimes), Decimal("0"))
            total_allowed = sum((p.time_allowed for p in spec.port_laytimes), Decimal("0"))
            excess = max(total_used - total_allowed, Decimal("0"))
        else:
            excess = sum((max(p.time_used - p.time_allowed, Decimal("0")) for p in spec.port_laytimes), Decimal("0"))
    else:
        assert spec.time_used is not None and spec.time_allowed is not None
        excess = max(spec.time_used - spec.time_allowed, Decimal("0"))

    total_charge = excess * spec.demurrage_rate
    if spec.precision_policy is not None:
        total_charge = spec.precision_policy.apply(total_charge)

    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "excess_laytime": str(excess),
            "laytime_unit": spec.time_unit,
            "reversible_laytime": spec.reversible_laytime,
        },
    )

    if not spec.shared_allocations:
        cf = build_fixed_cashflow(
            FixedCashFlowSpec(
                cashflow_id=CashFlowId(spec.cashflow_id_prefix),
                instrument_id=spec.instrument_id,
                currency=spec.currency,
                payer=spec.charterer,
                receiver=spec.owner,
                payment_date=spec.payment_date,
                determination_date=spec.determination_date,
                fixed_amount=total_charge,
                cashflow_type=CashFlowType.DEMURRAGE,
                economic_purpose=EconomicPurpose.COMPENSATION,
                leg_id=spec.leg_id,
                obligation_id=spec.obligation_id,
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
                metadata=meta,
            ),
            perspective_party=perspective_party if perspective_party is not None else spec.charterer,
        )
        return DemurrageResult(excess_laytime=excess, total_demurrage_amount=total_charge, cashflows=(cf,))

    dp = spec.precision_policy.decimal_places if (spec.precision_policy and spec.precision_policy.decimal_places is not None) else 2
    quantum = Decimal(10) ** (-dp)
    allocated = Decimal("0")
    flows: list[CashFlow] = []
    for idx, alloc in enumerate(spec.shared_allocations):
        if idx == len(spec.shared_allocations) - 1:
            part = total_charge - allocated
        else:
            part = (total_charge * alloc.share_fraction).quantize(quantum, rounding=ROUND_HALF_UP)
            allocated += part
        flows.append(
            build_fixed_cashflow(
                FixedCashFlowSpec(
                    cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-{alloc.party.party_id}"),
                    instrument_id=spec.instrument_id,
                    currency=spec.currency,
                    payer=alloc.party,
                    receiver=spec.owner,
                    payment_date=spec.payment_date,
                    determination_date=spec.determination_date,
                    fixed_amount=part,
                    cashflow_type=CashFlowType.DEMURRAGE,
                    economic_purpose=EconomicPurpose.COMPENSATION,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=meta,
                ),
                perspective_party=perspective_party if perspective_party is not None else alloc.party,
            )
        )
    return DemurrageResult(excess_laytime=excess, total_demurrage_amount=total_charge, cashflows=tuple(flows))
