"""Maintenance margin threshold evaluation and externally supplied funding requirements."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..identifiers import CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .classification import (
    ClearingArrangementKind,
    CollateralAssetKind,
    CollateralSegregationKind,
    MarginTypeKind,
)
from .collateral import (
    CollateralActionKind,
    CollateralTransferSpec,
    NonCashCollateralObligation,
    build_collateral_transfer,
)

__all__ = (
    "MaintenanceMarginSpec",
    "MaintenanceMarginOutcome",
    "evaluate_maintenance_margin",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MaintenanceMarginSpec:
    """Maintenance margin threshold and funding specification (accepts externally supplied balances/requirements)."""

    transfer_id: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    account_holder: PartyReference
    clearing_member_or_ccp: PartyReference
    payment_or_delivery_date: date | None
    current_equity_balance: Decimal
    maintenance_threshold: Decimal
    initial_margin_target: Decimal | None = None
    supplied_funding_requirement: Decimal | None = None
    restore_to_initial_margin: bool = True
    asset_kind: CollateralAssetKind = CollateralAssetKind.CASH
    asset_identifier: str | None = None
    segregation: CollateralSegregationKind = CollateralSegregationKind.SEGREGATED_OMNIBUS
    clearing_arrangement: ClearingArrangementKind = ClearingArrangementKind.CENTRALLY_CLEARED
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        object.__setattr__(self, "currency", CurrencyCode(str(self.currency)))
        object.__setattr__(
            self, "current_equity_balance", _exact_decimal(self.current_equity_balance, "current_equity_balance")
        )
        mt = _exact_decimal(self.maintenance_threshold, "maintenance_threshold")
        if mt < Decimal("0"):
            raise ValueError("maintenance_threshold must be >= 0")
        object.__setattr__(self, "maintenance_threshold", mt)
        if self.initial_margin_target is not None:
            imt = _exact_decimal(self.initial_margin_target, "initial_margin_target")
            if imt < mt:
                raise ValueError("initial_margin_target cannot be less than maintenance_threshold")
            object.__setattr__(self, "initial_margin_target", imt)
        if self.supplied_funding_requirement is not None:
            sfr = _exact_decimal(self.supplied_funding_requirement, "supplied_funding_requirement")
            if sfr < Decimal("0"):
                raise ValueError("supplied_funding_requirement must be >= 0")
            object.__setattr__(self, "supplied_funding_requirement", sfr)


@dataclass(frozen=True, slots=True, kw_only=True)
class MaintenanceMarginOutcome:
    """Maintenance threshold breach determination and required top-up transfer."""

    breached_threshold: bool
    funding_required: Decimal
    cashflow: CashFlow | None = None
    non_cash_obligation: NonCashCollateralObligation | None = None


def evaluate_maintenance_margin(
    spec: MaintenanceMarginSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> MaintenanceMarginOutcome:
    """Evaluate maintenance margin breach and emit top-up funding cashflow (or non-cash collateral obligation)."""
    if not isinstance(spec, MaintenanceMarginSpec):
        raise TypeError("Expected MaintenanceMarginSpec")

    if spec.supplied_funding_requirement is not None:
        funding = spec.supplied_funding_requirement
        breached = funding > Decimal("0")
    else:
        breached = spec.current_equity_balance < spec.maintenance_threshold
        if not breached:
            funding = Decimal("0")
        else:
            target = (
                spec.initial_margin_target
                if (spec.restore_to_initial_margin and spec.initial_margin_target is not None)
                else spec.maintenance_threshold
            )
            funding = max(target - spec.current_equity_balance, Decimal("0"))

    if funding == Decimal("0"):
        return MaintenanceMarginOutcome(breached_threshold=breached, funding_required=Decimal("0"))

    out = build_collateral_transfer(
        CollateralTransferSpec(
            transfer_id=spec.transfer_id,
            instrument_id=spec.instrument_id,
            margin_type=MarginTypeKind.MAINTENANCE_MARGIN,
            action=CollateralActionKind.POST,
            asset_kind=spec.asset_kind,
            currency=spec.currency,
            deliverer=spec.account_holder,
            receiver=spec.clearing_member_or_ccp,
            amount_or_supplied_value=funding,
            payment_or_delivery_date=spec.payment_or_delivery_date,
            asset_identifier=spec.asset_identifier,
            segregation=spec.segregation,
            clearing_arrangement=spec.clearing_arrangement,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=spec.metadata,
        ),
        perspective_party=perspective_party if perspective_party is not None else spec.account_holder,
    )
    return MaintenanceMarginOutcome(
        breached_threshold=breached,
        funding_required=funding,
        cashflow=out.cashflow,
        non_cash_obligation=out.non_cash_obligation,
    )
