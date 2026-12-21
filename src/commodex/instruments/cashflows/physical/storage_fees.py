"""Physical storage fee cashflows: reservation, inventory holding, injection/withdrawal, tiers, free periods, and fuel (Section 8.3)."""

from __future__ import annotations

from collections.abc import Sequence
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
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, LocationId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from ..status import CashFlowState

__all__ = (
    "StorageBillingBasis",
    "StorageRateTier",
    "StorageFeeSpec",
    "build_storage_fee_cashflow",
)


class StorageBillingBasis(StrEnum):
    """Cadence/basis for inventory-holding storage charges."""

    DAILY = "daily"
    MONTHLY = "monthly"
    SEASONAL = "seasonal"


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageRateTier:
    """Progressive volume tier for tiered storage holding charges."""

    up_to_quantity: Decimal | None
    rate_per_unit_per_period: Decimal

    def __post_init__(self) -> None:
        if self.up_to_quantity is not None:
            u = _exact_decimal(self.up_to_quantity, "up_to_quantity")
            if u <= Decimal("0"):
                raise ValueError(f"up_to_quantity must be > 0 (got {u})")
            object.__setattr__(self, "up_to_quantity", u)
        r = _exact_decimal(self.rate_per_unit_per_period, "rate_per_unit_per_period")
        if r < Decimal("0"):
            raise ValueError(f"rate_per_unit_per_period must be >= 0 (got {r})")
        object.__setattr__(self, "rate_per_unit_per_period", r)


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageFeeSpec:
    """Comprehensive physical storage charge specification supporting reservation, holding, throughput, and fuel fees."""

    cashflow_id: CashFlowId | str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    customer: PartyReference
    operator: PartyReference
    payment_date: date | None
    billing_basis: StorageBillingBasis = StorageBillingBasis.MONTHLY
    accrual_start: date | None = None
    accrual_end: date | None = None
    fixed_reservation_fee: Decimal = Decimal("0")
    average_inventory: Decimal = Decimal("0")
    billing_periods: Decimal = Decimal("1")
    free_storage_periods: Decimal = Decimal("0")
    holding_rate_per_unit_per_period: Decimal = Decimal("0")
    tiered_holding_rates: Sequence[StorageRateTier] = ()
    minimum_inventory_quantity: Decimal = Decimal("0")
    minimum_inventory_fee: Decimal = Decimal("0")
    reserved_capacity_quantity: Decimal | None = None
    excess_volume_rate_per_unit: Decimal = Decimal("0")
    injected_quantity: Decimal = Decimal("0")
    injection_fee_per_unit: Decimal = Decimal("0")
    withdrawn_quantity: Decimal = Decimal("0")
    withdrawal_fee_per_unit: Decimal = Decimal("0")
    energy_and_fuel_charge: Decimal = Decimal("0")
    facility_location_id: LocationId | str | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        bb = (
            self.billing_basis
            if isinstance(self.billing_basis, StorageBillingBasis)
            else StorageBillingBasis(str(self.billing_basis))
        )
        object.__setattr__(self, "billing_basis", bb)
        for attr in (
            "fixed_reservation_fee",
            "average_inventory",
            "billing_periods",
            "free_storage_periods",
            "holding_rate_per_unit_per_period",
            "minimum_inventory_quantity",
            "minimum_inventory_fee",
            "excess_volume_rate_per_unit",
            "injected_quantity",
            "injection_fee_per_unit",
            "withdrawn_quantity",
            "withdrawal_fee_per_unit",
            "energy_and_fuel_charge",
        ):
            val = _exact_decimal(getattr(self, attr), attr)
            if val < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {val})")
            object.__setattr__(self, attr, val)
        if self.reserved_capacity_quantity is not None:
            rc = _exact_decimal(self.reserved_capacity_quantity, "reserved_capacity_quantity")
            if rc < Decimal("0"):
                raise ValueError("reserved_capacity_quantity must be >= 0")
            object.__setattr__(self, "reserved_capacity_quantity", rc)
        object.__setattr__(self, "tiered_holding_rates", tuple(self.tiered_holding_rates))


def _evaluate_tiered_holding(qty: Decimal, tiers: Sequence[StorageRateTier]) -> Decimal:
    remaining = qty
    prev_cap = Decimal("0")
    charge_per_period = Decimal("0")
    for tier in tiers:
        if remaining <= Decimal("0"):
            break
        if tier.up_to_quantity is None:
            band_qty = remaining
        else:
            band_cap = max(tier.up_to_quantity - prev_cap, Decimal("0"))
            band_qty = min(remaining, band_cap)
            prev_cap = tier.up_to_quantity
        charge_per_period += band_qty * tier.rate_per_unit_per_period
        remaining -= band_qty
    return charge_per_period


def build_storage_fee_cashflow(
    spec: StorageFeeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CashFlow:
    """Compute decomposed physical storage fees (reservation, holding/tiered, free-period, excess, I/W, fuel)."""
    if not isinstance(spec, StorageFeeSpec):
        raise TypeError(f"Expected StorageFeeSpec, got {type(spec).__name__}")
    ccy = CurrencyCode(str(spec.currency))
    persp = perspective_party if perspective_party is not None else spec.customer

    chargeable_periods = max(spec.billing_periods - spec.free_storage_periods, Decimal("0"))
    billable_inv = max(spec.average_inventory, spec.minimum_inventory_quantity)

    if spec.tiered_holding_rates:
        holding_raw = _evaluate_tiered_holding(billable_inv, spec.tiered_holding_rates) * chargeable_periods
    else:
        holding_raw = billable_inv * spec.holding_rate_per_unit_per_period * chargeable_periods
    holding_fee = max(holding_raw, spec.minimum_inventory_fee) if chargeable_periods > Decimal("0") else Decimal("0")

    excess_qty = (
        max(spec.average_inventory - spec.reserved_capacity_quantity, Decimal("0"))
        if spec.reserved_capacity_quantity is not None
        else Decimal("0")
    )
    excess_fee = excess_qty * spec.excess_volume_rate_per_unit * chargeable_periods
    inj_fee = spec.injected_quantity * spec.injection_fee_per_unit
    wd_fee = spec.withdrawn_quantity * spec.withdrawal_fee_per_unit

    raw_items = [
        ("fixed_reservation", CashFlowComponentKind.CAPACITY, spec.fixed_reservation_fee, "Fixed storage reservation fee"),
        ("inventory_holding", CashFlowComponentKind.STORAGE, holding_fee, f"{spec.billing_basis.value} inventory holding fee"),
        ("excess_volume", CashFlowComponentKind.PENALTY, excess_fee, "Excess storage volume fee"),
        ("injection_fee", CashFlowComponentKind.STORAGE, inj_fee, "Storage injection fee"),
        ("withdrawal_fee", CashFlowComponentKind.STORAGE, wd_fee, "Storage withdrawal fee"),
        ("energy_and_fuel", CashFlowComponentKind.FEE, spec.energy_and_fuel_charge, "Storage energy and fuel charge"),
    ]

    total = sum((amt for _, _, amt, _ in raw_items), Decimal("0"))
    if spec.precision_policy is not None:
        total = spec.precision_policy.apply(total)
    obl = resolve_signed_obligation(total, str(ccy), nominal_payer=spec.customer, nominal_receiver=spec.operator)

    components = tuple(
        CashFlowComponent(
            component_id=cid,
            kind=kind,
            amount=amt,
            currency=ccy,
            direction=obl.direction_for(persp) if amt > Decimal("0") else resolve_signed_obligation(Decimal("0"), str(ccy), nominal_payer=spec.customer, nominal_receiver=spec.operator).direction_for(persp),
            description=desc,
        )
        for cid, kind, amt, desc in raw_items
        if amt > Decimal("0")
    )

    if obl.magnitude == Decimal("0"):
        cf_amt: KnownAmount | ZeroAmount = ZeroAmount(
            currency=ccy,
            reason="zero_storage_fee_or_within_free_period",
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.EXTINGUISHED,
        )
    else:
        cf_amt = KnownAmount(
            value=obl.magnitude,
            currency=ccy,
            formula="C_storage = reservation + holding + excess + injection + withdrawal + fuel",
            known_inputs={
                "chargeable_periods": chargeable_periods,
                "billable_inventory": billable_inv,
                "excess_quantity": excess_qty,
            },
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
        )
        state = CashFlowState(calculation_status=CalculationStatus.DETERMINED)

    meta = replace(
        spec.metadata,
        delivery_location_id=(
            LocationId(str(spec.facility_location_id))
            if spec.facility_location_id is not None
            else spec.metadata.delivery_location_id
        ),
        attributes={**dict(spec.metadata.attributes), "storage_billing_basis": spec.billing_basis.value},
    )
    return CashFlow(
        cashflow_id=CashFlowId(str(spec.cashflow_id)),
        instrument_id=InstrumentId(str(spec.instrument_id)),
        cashflow_type=CashFlowType.STORAGE_FEE,
        amount=cf_amt,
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
