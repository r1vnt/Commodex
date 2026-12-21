"""Freight charge cashflows: fixed, per-tonne, lump-sum, distance-linked, worldscale, multi-currency, and shared costs."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from enum import StrEnum

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, LocationId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import CurrencyConversion, FXFixing, FXRateSet, Money, _exact_decimal
from ..references import PartyReference

__all__ = (
    "FreightContractKind",
    "FreightPricingBasis",
    "CostShareAllocation",
    "FreightChargeSpec",
    "build_freight_charge_cashflows",
)


class FreightContractKind(StrEnum):
    """Contractual maritime or overland transportation arrangement."""

    VOYAGE_CHARTER = "voyage_charter"
    TIME_CHARTER = "time_charter"
    CONTRACT_OF_AFFREIGHTMENT = "contract_of_affreightment"
    RAIL_TRANSPORT = "rail_transport"
    ROAD_TRANSPORT = "road_transport"
    PIPELINE_TRANSPORT = "pipeline_transport"
    BARGE_TRANSPORT = "barge_transport"
    MULTIMODAL = "multimodal"


class FreightPricingBasis(StrEnum):
    """Calculation basis for freight consideration."""

    FIXED = "fixed"
    PER_TONNE = "per_tonne"
    LUMP_SUM = "lump_sum"
    DISTANCE_LINKED = "distance_linked"
    WORLDSCALE = "worldscale"


@dataclass(frozen=True, slots=True, kw_only=True)
class CostShareAllocation:
    """Co-shipper share allocation for shared cargo transportation costs."""

    party: PartyReference
    share_fraction: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.party, PartyReference):
            raise TypeError("party must be a PartyReference")
        f = _exact_decimal(self.share_fraction, "share_fraction")
        if f <= Decimal("0") or f > Decimal("1"):
            raise ValueError(f"share_fraction must lie in (0, 1] (got {f})")
        object.__setattr__(self, "share_fraction", f)


@dataclass(frozen=True, slots=True, kw_only=True)
class FreightChargeSpec:
    """Maritime, rail, road, pipeline, or COA freight payment specification."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    charterer_or_shipper: PartyReference
    carrier_or_owner: PartyReference
    payment_date: date | None
    contract_kind: FreightContractKind = FreightContractKind.VOYAGE_CHARTER
    pricing_basis: FreightPricingBasis = FreightPricingBasis.PER_TONNE
    fixed_or_lump_sum_amount: Decimal | None = None
    cargo_quantity: Decimal | None = None
    freight_rate: Decimal | None = None
    distance: Decimal | None = None
    distance_rate: Decimal | None = None
    worldscale_flat_rate: Decimal | None = None
    worldscale_points: Decimal | None = None
    loading_locations: tuple[LocationId | str, ...] = ()
    discharge_locations: tuple[LocationId | str, ...] = ()
    settlement_currency: CurrencyCode | str | None = None
    fx_conversion: CurrencyConversion | None = None
    fx_fixing: FXFixing | None = None
    fx_rate_set: FXRateSet | None = None
    shared_allocations: Sequence[CostShareAllocation] = ()
    determination_date: date | None = None
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        ck = (
            self.contract_kind
            if isinstance(self.contract_kind, FreightContractKind)
            else FreightContractKind(str(self.contract_kind))
        )
        pb = (
            self.pricing_basis
            if isinstance(self.pricing_basis, FreightPricingBasis)
            else FreightPricingBasis(str(self.pricing_basis))
        )
        object.__setattr__(self, "contract_kind", ck)
        object.__setattr__(self, "pricing_basis", pb)
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        if self.settlement_currency is not None:
            object.__setattr__(self, "settlement_currency", CurrencyCode(str(self.settlement_currency)))

        for attr in (
            "fixed_or_lump_sum_amount",
            "cargo_quantity",
            "freight_rate",
            "distance",
            "distance_rate",
            "worldscale_flat_rate",
            "worldscale_points",
        ):
            raw = getattr(self, attr)
            if raw is not None:
                v = _exact_decimal(raw, attr)
                if v < Decimal("0"):
                    raise ValueError(f"{attr} must be >= 0 (got {v})")
                object.__setattr__(self, attr, v)

        object.__setattr__(self, "loading_locations", tuple(LocationId(str(x)) for x in self.loading_locations))
        object.__setattr__(self, "discharge_locations", tuple(LocationId(str(x)) for x in self.discharge_locations))
        allocs = tuple(self.shared_allocations)
        if allocs:
            share_sum = sum((a.share_fraction for a in allocs), Decimal("0"))
            if abs(share_sum - Decimal("1")) > Decimal("1e-9"):
                raise ValueError(f"shared_allocations fractions must sum to 1 (got {share_sum})")
        object.__setattr__(self, "shared_allocations", allocs)

    def compute_gross_pricing_amount(self) -> Decimal:
        pb = self.pricing_basis
        if pb in (FreightPricingBasis.FIXED, FreightPricingBasis.LUMP_SUM):
            if self.fixed_or_lump_sum_amount is None:
                raise ValueError(f"{pb.value} requires fixed_or_lump_sum_amount")
            return self.fixed_or_lump_sum_amount
        if pb is FreightPricingBasis.PER_TONNE:
            if self.cargo_quantity is None or self.freight_rate is None:
                raise ValueError("PER_TONNE requires cargo_quantity and freight_rate")
            return self.cargo_quantity * self.freight_rate
        if pb is FreightPricingBasis.DISTANCE_LINKED:
            if self.distance is None or self.distance_rate is None:
                raise ValueError("DISTANCE_LINKED requires distance and distance_rate")
            qty_factor = self.cargo_quantity if self.cargo_quantity is not None else Decimal("1")
            return qty_factor * self.distance * self.distance_rate
        if pb is FreightPricingBasis.WORLDSCALE:
            if self.cargo_quantity is None or self.worldscale_flat_rate is None or self.worldscale_points is None:
                raise ValueError("WORLDSCALE requires cargo_quantity, worldscale_flat_rate, and worldscale_points")
            return self.cargo_quantity * self.worldscale_flat_rate * (self.worldscale_points / Decimal("100"))
        raise ValueError(f"Unsupported FreightPricingBasis: {pb!r}")


def build_freight_charge_cashflows(
    spec: FreightChargeSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> tuple[CashFlow, ...]:
    """Build single or shared-cargo freight cashflow(s), applying explicit FX conversion when multi-currency."""
    if not isinstance(spec, FreightChargeSpec):
        raise TypeError(f"Expected FreightChargeSpec, got {type(spec).__name__}")

    gross_pricing = spec.compute_gross_pricing_amount()
    pricing_ccy = CurrencyCode(str(spec.currency))
    settle_ccy = CurrencyCode(str(spec.settlement_currency)) if spec.settlement_currency else pricing_ccy

    if settle_ccy != pricing_ccy:
        converted = Money(gross_pricing, str(pricing_ccy)).convert(
            str(settle_ccy),
            conversion=spec.fx_conversion,
            fx_fixing=spec.fx_fixing,
            fx_rate_set=spec.fx_rate_set,
        )
        total_settle = converted.amount
    else:
        total_settle = gross_pricing

    if spec.precision_policy is not None:
        total_settle = spec.precision_policy.apply(total_settle)

    cf_type = (
        CashFlowType.TRANSPORT_FEE
        if spec.contract_kind in (FreightContractKind.RAIL_TRANSPORT, FreightContractKind.ROAD_TRANSPORT, FreightContractKind.PIPELINE_TRANSPORT)
        else CashFlowType.FREIGHT
    )
    attrs = dict(spec.metadata.attributes)
    attrs["freight_contract_kind"] = spec.contract_kind.value
    attrs["freight_pricing_basis"] = spec.pricing_basis.value
    if spec.loading_locations:
        attrs["loading_locations"] = tuple(str(x) for x in spec.loading_locations)
    if spec.discharge_locations:
        attrs["discharge_locations"] = tuple(str(x) for x in spec.discharge_locations)
    meta = replace(spec.metadata, attributes=attrs)

    if not spec.shared_allocations:
        return (
            build_fixed_cashflow(
                FixedCashFlowSpec(
                    cashflow_id=CashFlowId(spec.cashflow_id_prefix),
                    instrument_id=spec.instrument_id,
                    currency=settle_ccy,
                    payer=spec.charterer_or_shipper,
                    receiver=spec.carrier_or_owner,
                    payment_date=spec.payment_date,
                    determination_date=spec.determination_date,
                    fixed_amount=total_settle,
                    cashflow_type=cf_type,
                    economic_purpose=EconomicPurpose.SERVICE_CHARGE,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=meta,
                ),
                perspective_party=perspective_party if perspective_party is not None else spec.charterer_or_shipper,
            ),
        )

    # Shared cargo transportation cost allocation with exact Decimal conservation
    dp = spec.precision_policy.decimal_places if (spec.precision_policy and spec.precision_policy.decimal_places is not None) else 2
    quantum = Decimal(10) ** (-dp)
    allocated = Decimal("0")
    flows: list[CashFlow] = []
    for idx, alloc in enumerate(spec.shared_allocations):
        if idx == len(spec.shared_allocations) - 1:
            part = total_settle - allocated
        else:
            part = (total_settle * alloc.share_fraction).quantize(quantum, rounding=ROUND_HALF_UP)
            allocated += part
        alloc_meta = replace(
            meta,
            attributes={**dict(meta.attributes), "cost_share_fraction": str(alloc.share_fraction)},
        )
        flows.append(
            build_fixed_cashflow(
                FixedCashFlowSpec(
                    cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-{alloc.party.party_id}"),
                    instrument_id=spec.instrument_id,
                    currency=settle_ccy,
                    payer=alloc.party,
                    receiver=spec.carrier_or_owner,
                    payment_date=spec.payment_date,
                    determination_date=spec.determination_date,
                    fixed_amount=part,
                    cashflow_type=cf_type,
                    economic_purpose=EconomicPurpose.SERVICE_CHARGE,
                    leg_id=spec.leg_id,
                    obligation_id=spec.obligation_id,
                    precision_policy=spec.precision_policy,
                    provenance=spec.provenance,
                    metadata=alloc_meta,
                ),
                perspective_party=perspective_party if perspective_party is not None else alloc.party,
            )
        )
    return tuple(flows)
