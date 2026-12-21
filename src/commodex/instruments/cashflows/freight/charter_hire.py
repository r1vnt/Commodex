"""Time-charter daily/periodic hire, advance hire payments, commission deductions, and off-hire adjustments."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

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
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState

__all__ = (
    "OffHireDeduction",
    "CharterHirePeriodSpec",
    "CharterHireSpec",
    "build_charter_hire_cashflows",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OffHireDeduction:
    """Off-hire event reducing payable charter hire (or triggering a refund if hire was paid in advance)."""

    event_id: str
    off_hire_days: Decimal
    reason: str
    override_daily_rate: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _text(self.event_id, "event_id"))
        days = _exact_decimal(self.off_hire_days, "off_hire_days")
        if days < Decimal("0"):
            raise ValueError(f"off_hire_days must be >= 0 (got {days})")
        object.__setattr__(self, "off_hire_days", days)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        if self.override_daily_rate is not None:
            r = _exact_decimal(self.override_daily_rate, "override_daily_rate")
            if r < Decimal("0"):
                raise ValueError("override_daily_rate must be >= 0")
            object.__setattr__(self, "override_daily_rate", r)


@dataclass(frozen=True, slots=True, kw_only=True)
class CharterHirePeriodSpec:
    """Single periodic time-charter hire instalment (in advance or in arrears)."""

    period_id: str
    period_start: date
    period_end: date
    hire_days: Decimal
    payment_date: date | None
    paid_in_advance: bool = True
    off_hire_deductions: Sequence[OffHireDeduction] = ()
    prior_advance_hire_paid: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        if type(self.period_start) is not date or type(self.period_end) is not date:
            raise TypeError("period_start and period_end must be datetime.date instances")
        if self.period_end < self.period_start:
            raise ValueError("period_end cannot precede period_start")
        days = _exact_decimal(self.hire_days, "hire_days")
        if days < Decimal("0"):
            raise ValueError("hire_days must be >= 0")
        object.__setattr__(self, "hire_days", days)
        object.__setattr__(self, "off_hire_deductions", tuple(self.off_hire_deductions))
        if self.prior_advance_hire_paid is not None:
            p = _exact_decimal(self.prior_advance_hire_paid, "prior_advance_hire_paid")
            if p < Decimal("0"):
                raise ValueError("prior_advance_hire_paid must be >= 0")
            object.__setattr__(self, "prior_advance_hire_paid", p)


@dataclass(frozen=True, slots=True, kw_only=True)
class CharterHireSpec:
    """Time-charter hire schedule specification (daily rate, address commission, off-hire adjustments)."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    charterer: PartyReference
    owner: PartyReference
    daily_hire_rate: Decimal
    address_commission_fraction: Decimal = Decimal("0")
    periods: Sequence[CharterHirePeriodSpec]
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        r = _exact_decimal(self.daily_hire_rate, "daily_hire_rate")
        if r < Decimal("0"):
            raise ValueError("daily_hire_rate must be >= 0")
        comm = _exact_decimal(self.address_commission_fraction, "address_commission_fraction")
        if comm < Decimal("0") or comm >= Decimal("1"):
            raise ValueError("address_commission_fraction must lie in [0, 1)")
        object.__setattr__(self, "daily_hire_rate", r)
        object.__setattr__(self, "address_commission_fraction", comm)
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("CharterHireSpec requires at least one CharterHirePeriodSpec")
        object.__setattr__(self, "periods", ps)


def build_charter_hire_cashflows(
    spec: CharterHireSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Generate decomposed time-charter hire cashflows including advance payments and off-hire adjustments."""
    if not isinstance(spec, CharterHireSpec):
        raise TypeError(f"Expected CharterHireSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.charterer
    flows: list[CashFlow] = []

    for period in spec.periods:
        gross_hire = period.hire_days * spec.daily_hire_rate
        off_hire_total = sum(
            (d.off_hire_days * (d.override_daily_rate if d.override_daily_rate is not None else spec.daily_hire_rate) for d in period.off_hire_deductions),
            Decimal("0"),
        )
        net_before_comm = gross_hire - off_hire_total
        address_comm = max(net_before_comm, Decimal("0")) * spec.address_commission_fraction
        net_hire = net_before_comm - address_comm

        # If advance hire was already paid and subsequent off-hire makes net_hire < prior_advance_hire_paid,
        # emit the exact incremental refund/adjustment (reversing payer/receiver so Owner refunds Charterer!).
        if period.prior_advance_hire_paid is not None:
            payable_signed = net_hire - period.prior_advance_hire_paid
            cf_type = CashFlowType.ADJUSTMENT
            ep = EconomicPurpose.REFUND_OR_CORRECTION
        else:
            payable_signed = net_hire
            cf_type = CashFlowType.CHARTER_HIRE
            ep = EconomicPurpose.SERVICE_CHARGE

        if spec.precision_policy is not None:
            sign = Decimal("-1") if payable_signed < Decimal("0") else Decimal("1")
            payable_signed = sign * spec.precision_policy.apply(abs(payable_signed))

        obl = resolve_signed_obligation(payable_signed, str(ccy), nominal_payer=spec.charterer, nominal_receiver=spec.owner)
        comp_items = [
            ("gross_hire", CashFlowComponentKind.FREIGHT, gross_hire, "Gross charter hire"),
            ("off_hire_deduction", CashFlowComponentKind.DISCOUNT, -off_hire_total, "Off-hire deduction"),
            ("address_commission", CashFlowComponentKind.COMMISSION, -address_comm, "Charterer address commission"),
        ]
        components = tuple(
            CashFlowComponent(
                component_id=cid,
                kind=k,
                amount=abs(v),
                currency=ccy,
                direction=resolve_signed_obligation(v, str(ccy), nominal_payer=spec.charterer, nominal_receiver=spec.owner).direction_for(persp),
                description=desc,
            )
            for cid, k, v, desc in comp_items
            if v != Decimal("0")
        )

        if obl.magnitude == Decimal("0"):
            amt: KnownAmount | ZeroAmount = ZeroAmount(currency=ccy, reason="zero_net_charter_hire")
            state = CashFlowState(
                calculation_status=CalculationStatus.DETERMINED,
                obligation_status=ObligationStatus.EXTINGUISHED,
            )
        else:
            amt = KnownAmount(
                value=obl.magnitude,
                currency=ccy,
                formula="net_hire = (hire_days * daily_rate - off_hire) * (1 - address_commission)",
                known_inputs={
                    "hire_days": period.hire_days,
                    "daily_hire_rate": spec.daily_hire_rate,
                    "off_hire_deduction": off_hire_total,
                    "address_commission": address_comm,
                },
                precision_policy=spec.precision_policy,
                provenance=spec.provenance,
            )
            state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

        meta = replace(
            spec.metadata,
            attributes={
                **dict(spec.metadata.attributes),
                "paid_in_advance": period.paid_in_advance,
                "off_hire_events": tuple(d.event_id for d in period.off_hire_deductions),
            },
        )
        flows.append(
            CashFlow(
                cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-{period.period_id}"),
                instrument_id=InstrumentId(str(spec.instrument_id)),
                cashflow_type=cf_type,
                amount=amt,
                currency=ccy,
                direction=obl.direction_for(persp),
                payment_date=period.payment_date,
                accrual_start=period.period_start,
                accrual_end=period.period_end,
                payer=obl.payer,
                receiver=obl.receiver,
                leg_id=LegId(str(spec.leg_id)) if spec.leg_id is not None else None,
                obligation_id=ObligationId(str(spec.obligation_id)) if spec.obligation_id is not None else None,
                economic_purpose=ep,
                status=CashFlowStatus.CONFIRMED,
                state=state,
                components=components,
                metadata=meta,
            )
        )
    return tuple(flows)
