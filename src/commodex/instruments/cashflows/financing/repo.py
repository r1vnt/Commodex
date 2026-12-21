"""Commodity repurchase agreement (repo) purchase and repurchase consideration cashflows."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from ....core.conventions import day_count as dc
from ..amounts import AmountPrecisionPolicy, AmountProvenance
from ..base import CashFlow
from ..contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ..enums import CashFlowType, EconomicPurpose
from ..identifiers import CashFlowId, CurrencyCode, InstrumentId, LegId, ObligationId
from ..metadata import CashFlowMetadata
from ..money import _exact_decimal
from ..references import PartyReference
from .interest import FinancingArrangementKind

__all__ = (
    "CommodityRepoSpec",
    "CommodityRepoResult",
    "build_commodity_repo_cashflows",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommodityRepoSpec:
    """Commodity repo purchase leg and repurchase leg separating financing principal from repo interest."""

    cashflow_id_prefix: str
    instrument_id: InstrumentId | str
    currency: CurrencyCode | str
    seller_borrower: PartyReference
    buyer_financier: PartyReference
    purchase_date: date
    repurchase_date: date
    quantity: Decimal
    spot_unit_price: Decimal
    haircut_fraction: Decimal = Decimal("0")
    repo_rate: Decimal
    day_count_convention: dc.DayCountConvention | str = "ACT/360"
    leg_id: LegId | str | None = None
    obligation_id: ObligationId | str | None = None
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    metadata: CashFlowMetadata = field(default_factory=CashFlowMetadata)

    def __post_init__(self) -> None:
        if type(self.purchase_date) is not date or type(self.repurchase_date) is not date:
            raise TypeError("purchase_date and repurchase_date must be datetime.date instances")
        if self.repurchase_date < self.purchase_date:
            raise ValueError("repurchase_date cannot precede purchase_date")
        q = _exact_decimal(self.quantity, "quantity")
        p = _exact_decimal(self.spot_unit_price, "spot_unit_price")
        hc = _exact_decimal(self.haircut_fraction, "haircut_fraction")
        r = _exact_decimal(self.repo_rate, "repo_rate")
        if q <= Decimal("0") or p <= Decimal("0") or hc < Decimal("0") or hc >= Decimal("1"):
            raise ValueError("Invalid quantity, spot_unit_price, or haircut_fraction for CommodityRepoSpec")
        object.__setattr__(self, "quantity", q)
        object.__setattr__(self, "spot_unit_price", p)
        object.__setattr__(self, "haircut_fraction", hc)
        object.__setattr__(self, "repo_rate", r)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommodityRepoResult:
    """Separated purchase principal, repurchase principal, and repo financing interest cashflows."""

    purchase_consideration: Decimal
    repo_interest_amount: Decimal
    total_repurchase_consideration: Decimal
    year_fraction: Decimal
    purchase_cashflow: CashFlow
    repurchase_principal_cashflow: CashFlow
    repo_interest_cashflow: CashFlow


def build_commodity_repo_cashflows(
    spec: CommodityRepoSpec,
    *,
    perspective_party: PartyReference | str | None = None,
) -> CommodityRepoResult:
    """Build purchase leg, repurchase principal leg, and repo interest leg via Core ``year_fraction``."""
    if not isinstance(spec, CommodityRepoSpec):
        raise TypeError(f"Expected CommodityRepoSpec, got {type(spec).__name__}")
    alpha = dc.year_fraction(spec.purchase_date, spec.repurchase_date, spec.day_count_convention)
    purchase_amt = spec.quantity * spec.spot_unit_price * (Decimal("1") - spec.haircut_fraction)
    repo_int = purchase_amt * spec.repo_rate * alpha
    if spec.precision_policy is not None:
        purchase_amt = spec.precision_policy.apply(purchase_amt)
        sign_i = Decimal("-1") if repo_int < Decimal("0") else Decimal("1")
        repo_int = sign_i * spec.precision_policy.apply(abs(repo_int))

    persp = perspective_party if perspective_party is not None else spec.seller_borrower
    meta = replace(
        spec.metadata,
        attributes={
            **dict(spec.metadata.attributes),
            "financing_arrangement": FinancingArrangementKind.COMMODITY_REPO.value,
            "day_count_convention": str(spec.day_count_convention),
        },
    )

    # Opening purchase leg: buyer_financier advances cash to seller_borrower
    purch_cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-PURCHASE"),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.buyer_financier,
            receiver=spec.seller_borrower,
            payment_date=spec.purchase_date,
            fixed_amount=purchase_amt,
            cashflow_type=CashFlowType.REPO,
            economic_purpose=EconomicPurpose.FINANCING_PRINCIPAL,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=persp,
    )
    # Closing repurchase principal leg: seller_borrower repays principal to buyer_financier
    repurch_prin_cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-REPURCHASE-PRIN"),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.seller_borrower,
            receiver=spec.buyer_financier,
            payment_date=spec.repurchase_date,
            fixed_amount=purchase_amt,
            cashflow_type=CashFlowType.REPAYMENT,
            economic_purpose=EconomicPurpose.FINANCING_PRINCIPAL,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=persp,
    )
    # Closing repo interest leg: separated as FINANCING_EXPENSE_OR_INCOME
    repo_int_cf = build_fixed_cashflow(
        FixedCashFlowSpec(
            cashflow_id=CashFlowId(f"{spec.cashflow_id_prefix}-REPURCHASE-INT"),
            instrument_id=spec.instrument_id,
            currency=spec.currency,
            payer=spec.seller_borrower,
            receiver=spec.buyer_financier,
            payment_date=spec.repurchase_date,
            accrual_start=spec.purchase_date,
            accrual_end=spec.repurchase_date,
            fixed_amount=repo_int,
            cashflow_type=CashFlowType.INTEREST,
            economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
            leg_id=spec.leg_id,
            obligation_id=spec.obligation_id,
            precision_policy=spec.precision_policy,
            provenance=spec.provenance,
            metadata=meta,
        ),
        perspective_party=persp,
    )

    return CommodityRepoResult(
        purchase_consideration=purchase_amt,
        repo_interest_amount=repo_int,
        total_repurchase_consideration=purchase_amt + repo_int,
        year_fraction=alpha,
        purchase_cashflow=purch_cf,
        repurchase_principal_cashflow=repurch_prin_cf,
        repo_interest_cashflow=repo_int_cf,
    )
