"""Port, terminal, canal transit, pilotage, and handling charges across multiple ports and currencies."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...specifications.identifiers import _text
from ..amounts import AmountPrecisionPolicy, AmountProvenance, KnownAmount, ZeroAmount
from ..base import CashFlow
from ..components import CashFlowComponent
from ..direction import resolve_signed_obligation
from ..enums import (
    CalculationStatus,
    CashFlowComponentKind,
    CashFlowStatus,
    CashFlowType,
    EconomicPurpose,
    ObligationStatus,
)
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, LocationId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import CurrencyConversion, FXFixing, FXRateSet, Money, _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState

__all__ = (
    "PortChargeKind",
    "PortChargeLine",
    "PortChargesSpec",
    "build_port_charge_cashflows",
)


class PortChargeKind(StrEnum):
    """Category of port, terminal, or canal charge."""

    PORT_DUES = "port_dues"
    TERMINAL_HANDLING = "terminal_handling"
    CANAL_TRANSIT = "canal_transit"
    PILOTAGE_AND_TOWAGE = "pilotage_and_towage"
    BERTH_CHARGE = "berth_charge"
    WHARFAGE = "wharfage"


@dataclass(frozen=True, slots=True, kw_only=True)
class PortChargeLine:
    """Single port, terminal, or canal charge item denominated in its local/billing currency."""

    line_id: str
    port_location_id: LocationId | str
    kind: PortChargeKind
    amount: Decimal
    currency: CurrencyCode | str
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "line_id", _text(self.line_id, "line_id"))
        object.__setattr__(self, "port_location_id", LocationId(str(self.port_location_id)))
        k = self.kind if isinstance(self.kind, PortChargeKind) else PortChargeKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        amt = _exact_decimal(self.amount, "amount")
        if amt < Decimal("0"):
            raise ValueError(f"PortChargeLine.amount must be >= 0 (got {amt})")
        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        if self.description is not None:
            object.__setattr__(self, "description", _text(self.description, "description"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PortChargesSpec:
    """Multi-port, multi-currency port/terminal/canal charge aggregation specification."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    lines: Sequence[PortChargeLine]
    settlement_currency: CurrencyCode | str | None = None
    fx_rate_set: FXRateSet | None = None
    fx_conversions: Sequence[CurrencyConversion] = ()
    fx_fixings: Sequence[FXFixing] = ()
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        ls = tuple(self.lines)
        if not ls:
            raise ValueError("PortChargesSpec requires at least one PortChargeLine")
        object.__setattr__(self, "lines", ls)
        if self.settlement_currency is not None:
            object.__setattr__(self, "settlement_currency", CurrencyCode(str(self.settlement_currency)))
        object.__setattr__(self, "fx_conversions", tuple(self.fx_conversions))
        object.__setattr__(self, "fx_fixings", tuple(self.fx_fixings))


def _convert_line_if_requested(spec: PortChargesSpec, line: PortChargeLine) -> tuple[Decimal, CurrencyCode]:
    if spec.settlement_currency is None or line.currency == spec.settlement_currency:
        return (line.amount, line.currency)
    target = spec.settlement_currency
    m = Money(line.amount, str(line.currency))
    if spec.fx_rate_set is not None:
        return (m.convert(str(target), fx_rate_set=spec.fx_rate_set).amount, target)
    for conv in spec.fx_conversions:
        if {conv.source_currency, conv.target_currency} == {line.currency, target}:
            return (m.convert(str(target), conversion=conv).amount, target)
    for fix in spec.fx_fixings:
        if {fix.base, fix.quote} == {str(line.currency), str(target)}:
            return (m.convert(str(target), fx_fixing=fix).amount, target)
    raise ValueError(f"No explicit FX conversion supplied for port charge {line.line_id!r} ({line.currency} -> {target})")


def build_port_charge_cashflows(
    spec: PortChargesSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Generate per-currency port/terminal/canal :class:`CashFlow` records (or single currency with explicit FX)."""
    if not isinstance(spec, PortChargesSpec):
        raise TypeError(f"Expected PortChargesSpec, got {type(spec).__name__}")
    persp = perspective_party if perspective_party is not None else spec.payer

    grouped: dict[CurrencyCode, list[tuple[PortChargeLine, Decimal]]] = {}
    for line in spec.lines:
        amt, ccy = _convert_line_if_requested(spec, line)
        grouped.setdefault(ccy, []).append((line, amt))

    flows: list[CashFlow] = []
    for ccy, entries in sorted(grouped.items(), key=lambda kv: str(kv[0])):
        total = sum((amt for _, amt in entries), Decimal("0"))
        if spec.precision_policy is not None:
            total = spec.precision_policy.apply(total)
        obl = resolve_signed_obligation(total, str(ccy), nominal_payer=spec.payer, nominal_receiver=spec.receiver)

        components = tuple(
            CashFlowComponent(
                component_id=line.line_id,
                kind=CashFlowComponentKind.FEE,
                amount=amt,
                currency=ccy,
                direction=obl.direction_for(persp),
                description=line.description or f"{line.kind.value} at {line.port_location_id}",
                attributes={"port_location_id": str(line.port_location_id), "port_charge_kind": line.kind.value},
            )
            for line, amt in entries
        )
        if obl.magnitude == Decimal("0"):
            cf_amt: KnownAmount | ZeroAmount = ZeroAmount(currency=ccy, reason="zero_port_charges")
            state = CashFlowState(
                calculation_status=CalculationStatus.DETERMINED,
                obligation_status=ObligationStatus.EXTINGUISHED,
            )
        else:
            cf_amt = KnownAmount(
                value=obl.magnitude,
                currency=ccy,
                formula="C_port = sum(port_terminal_canal_lines)",
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
            state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

        ports = tuple(dict.fromkeys(str(line.port_location_id) for line, _ in entries))
        meta = replace(spec.metadata, attributes={**dict(spec.metadata.attributes), "ports": ports})
        flows.append(
            CashFlow(
                cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-{ccy}"),
                instrument_id=InstrumentId(str(spec.instrument_id)),
                cashflow_type=CashFlowType.PORT_CHARGE,
                amount=cf_amt,
                currency=ccy,
                direction=obl.direction_for(persp),
                payment_date=spec.payment_date,
                payer=obl.payer,
                receiver=obl.receiver,
                leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
                obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
                economic_purpose=EconomicPurpose.SERVICE_CHARGE,
                status=CashFlowStatus.CONFIRMED,
                state=state,
                components=components,
                metadata=meta,
            )
        )
    return tuple(flows)
