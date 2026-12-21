"""Pipeline, rail, truck, and terminal transportation fee cashflows."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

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
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState

__all__ = (
    "TransportMode",
    "TransportFeeSpec",
    "build_transport_fee_cashflow",
)


class TransportMode(StrEnum):
    """Physical commodity transportation mode."""

    PIPELINE = "pipeline"
    RAIL = "rail"
    TRUCK = "truck"
    BARGE = "barge"
    TERMINAL = "terminal"


@dataclass(frozen=True, slots=True, kw_only=True)
class TransportFeeSpec:
    """Pipeline, rail, truck, or terminal tariff cashflow specification."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    shipper: PartyReference
    carrier: PartyReference
    payment_date: date | None
    mode: TransportMode
    fixed_tariff: Decimal = Decimal("0")
    throughput_quantity: Decimal = Decimal("0")
    variable_tariff_per_unit: Decimal = Decimal("0")
    fuel_surcharge: Decimal = Decimal("0")
    terminal_handling_fee: Decimal = Decimal("0")
    accrual_start: date | None = None
    accrual_end: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        m = self.mode if isinstance(self.mode, TransportMode) else TransportMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        for attr in ("fixed_tariff", "throughput_quantity", "variable_tariff_per_unit", "fuel_surcharge", "terminal_handling_fee"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)


def build_transport_fee_cashflow(
    spec: TransportFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Compute decomposed pipeline/rail/truck/terminal transportation tariff cashflow."""
    if not isinstance(spec, TransportFeeSpec):
        raise TypeError(f"Expected TransportFeeSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.shipper

    var_charge = spec.throughput_quantity * spec.variable_tariff_per_unit
    items = [
        ("fixed_tariff", CashFlowComponentKind.FREIGHT, spec.fixed_tariff, f"{spec.mode.value} fixed tariff"),
        ("variable_throughput", CashFlowComponentKind.FREIGHT, var_charge, f"{spec.mode.value} variable throughput tariff"),
        ("fuel_surcharge", CashFlowComponentKind.FEE, spec.fuel_surcharge, "Transportation fuel surcharge"),
        ("terminal_handling", CashFlowComponentKind.FEE, spec.terminal_handling_fee, "Terminal handling charge"),
    ]
    total = sum((a for _, _, a, _ in items), Decimal("0"))
    if spec.precision_policy is not None:
        total = spec.precision_policy.apply(total)
    obl = resolve_signed_obligation(total, str(ccy), nominal_payer=spec.shipper, nominal_receiver=spec.carrier)

    components = tuple(
        CashFlowComponent(
            component_id=cid,
            kind=k,
            amount=a,
            currency=ccy,
            direction=obl.direction_for(persp),
            description=desc,
        )
        for cid, k, a, desc in items
        if a > Decimal("0")
    )

    if obl.magnitude == Decimal("0"):
        amt: KnownAmount | ZeroAmount = ZeroAmount(currency=ccy, reason="zero_transport_fee")
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
        )
    else:
        amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="C_transport = fixed_tariff + Q * variable_tariff + fuel_surcharge + handling",
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

    meta = replace(
        spec.metadata,
        attributes={**dict(spec.metadata.attributes), "transport_mode": spec.mode.value},
    )
    cf_type = CashFlowType.HANDLING_FEE if spec.mode is TransportMode.TERMINAL and spec.terminal_handling_fee == total and total > Decimal("0") else CashFlowType.TRANSPORT_FEE
    return CashFlow(
        cashflow_id=CashFlowId(str(spec.cashflow_id)),
        instrument_id=InstrumentId(str(spec.instrument_id)),
        cashflow_type=cf_type,
        amount=amt,
        currency=ccy,
        direction=obl.direction_for(persp),
        payment_date=spec.payment_date,
        accrual_start=spec.accrual_start,
        accrual_end=spec.accrual_end,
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
