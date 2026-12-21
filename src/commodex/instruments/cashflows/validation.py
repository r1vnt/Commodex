"""Structural, temporal, monetary, and contractual validation for individual cashflows and collections."""

from __future__ import annotations

from . import exceptions as errors

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from .base import CashFlow
from .enums import (
    AmountCertainty,
    CashFlowStatus,
    NettingEligibility,
    SettlementMethod,
)
from .identifiers import CashFlowId
from .projection.models import is_determined_obligation

__all__ = (
    "ValidationCategory",
    "ValidationSeverity",
    "ValidationIssue",
    "CashFlowValidationReport",
    "validate_cashflow",
    "validate_cashflows",
)

_ZERO = Decimal("0")


class ValidationCategory(StrEnum):
    """Domain of a cashflow validation check."""

    STRUCTURAL = "structural"
    TEMPORAL = "temporal"
    MONETARY = "monetary"
    CONTRACTUAL = "contractual"


class ValidationSeverity(StrEnum):
    """Whether a validation finding is a blocking error or advisory warning."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True, kw_only=True)
class ValidationIssue:
    """Single validation finding emitted for a cashflow or cashflow set."""

    code: str
    category: ValidationCategory
    severity: ValidationSeverity
    message: str
    cashflow_id: CashFlowId | None = None
    field: str | None = None


@dataclass(frozen=True, kw_only=True)
class CashFlowValidationReport:
    """Immutable validation report summarizing structural, temporal, monetary, and contractual checks."""

    issues: tuple[ValidationIssue, ...] = ()

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity is ValidationSeverity.ERROR)

    @property
    def warnings(self) -> tuple[ValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity is ValidationSeverity.WARNING)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0

    def raise_if_invalid(self) -> None:
        if not self.is_valid:
            summary = "; ".join(f"[{e.code}] {e.message}" for e in self.errors)
            by_code = {
                "DUPLICATE_CASHFLOW_ID": errors.DuplicateCashFlowError,
                "CURRENCY_MISMATCH": errors.CurrencyMismatchError,
                "MISSING_PAYMENT_DATE": errors.InvalidPaymentDateError,
                "PAYMENT_DATE_OUTSIDE_WINDOW": errors.InvalidPaymentDateError,
                "INVALID_ACCRUAL_WINDOW": errors.InvalidAccrualPeriodError,
                "COMPONENT_SUM_MISMATCH": errors.InvalidCashFlowAmountError,
                "SETTLED_WITHOUT_RESOLVED_AMOUNT": errors.InvalidCashFlowStatusError,
                "SELF_PAYMENT": errors.InvalidCashFlowDirectionError,
                "CLEARING_BILATERAL_CONFLICT": errors.IncompatibleNettingError,
            }
            findings = self.errors
            error = by_code.get(findings[0].code, errors.CashFlowValidationError)
            if len({item.code for item in findings}) > 1:
                error = errors.CashFlowValidationError
            raise error(f"CashFlow validation failed: {summary}",
                        cashflow_id=findings[0].cashflow_id if len(findings) == 1 else None,
                        field=findings[0].field if len(findings) == 1 else None,
                        context={"issues": tuple(item.code for item in findings)})


def validate_cashflow(
    cashflow: CashFlow,
    *,
    require_parties: bool = False,
    require_payment_date: bool = False,
    require_determined: bool = False,
    check_component_sum: bool = True,
) -> CashFlowValidationReport:
    """Validate a single :class:`CashFlow` across structural, temporal, monetary, and contractual rules."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")

    issues: list[ValidationIssue] = []
    cid = cashflow.cashflow_id

    # 1. Structural checks
    if cashflow.amount.currency != cashflow.currency:
        issues.append(
            ValidationIssue(
                code="CURRENCY_MISMATCH",
                category=ValidationCategory.STRUCTURAL,
                severity=ValidationSeverity.ERROR,
                message=f"Amount currency ({cashflow.amount.currency}) != cashflow currency ({cashflow.currency})",
                cashflow_id=cid,
                field="currency",
            )
        )
    if cashflow.version < 1:
        issues.append(
            ValidationIssue(
                code="INVALID_VERSION",
                category=ValidationCategory.STRUCTURAL,
                severity=ValidationSeverity.ERROR,
                message=f"version must be >= 1 (got {cashflow.version})",
                cashflow_id=cid,
                field="version",
            )
        )

    # 2. Temporal checks
    eff_pay = cashflow.effective_payment_date
    if require_payment_date and eff_pay is None:
        issues.append(
            ValidationIssue(
                code="MISSING_PAYMENT_DATE",
                category=ValidationCategory.TEMPORAL,
                severity=ValidationSeverity.ERROR,
                message="Payment date is required but missing",
                cashflow_id=cid,
                field="payment_date",
            )
        )
    if cashflow.accrual_start is not None and cashflow.accrual_end is not None:
        if cashflow.accrual_end < cashflow.accrual_start:
            issues.append(
                ValidationIssue(
                    code="INVALID_ACCRUAL_WINDOW",
                    category=ValidationCategory.TEMPORAL,
                    severity=ValidationSeverity.ERROR,
                    message="accrual_end precedes accrual_start",
                    cashflow_id=cid,
                    field="accrual_end",
                )
            )
    if cashflow.determination_date is not None and eff_pay is not None and cashflow.determination_date > eff_pay:
        issues.append(
            ValidationIssue(
                code="DETERMINATION_AFTER_PAYMENT",
                category=ValidationCategory.TEMPORAL,
                severity=ValidationSeverity.WARNING,
                message=f"determination_date ({cashflow.determination_date}) is after payment_date ({eff_pay})",
                cashflow_id=cid,
                field="determination_date",
            )
        )
    if cashflow.metadata.payment_window is not None and eff_pay is not None:
        if not cashflow.metadata.payment_window.contains(eff_pay):
            issues.append(
                ValidationIssue(
                    code="PAYMENT_DATE_OUTSIDE_WINDOW",
                    category=ValidationCategory.TEMPORAL,
                    severity=ValidationSeverity.WARNING,
                    message=f"payment_date ({eff_pay}) falls outside contractual payment_window",
                    cashflow_id=cid,
                    field="payment_date",
                )
            )

    # 3. Monetary checks
    if require_determined and not is_determined_obligation(cashflow):
        issues.append(
            ValidationIssue(
                code="NOT_DETERMINED",
                category=ValidationCategory.MONETARY,
                severity=ValidationSeverity.ERROR,
                message=f"CashFlow is not definitively determined (certainty={cashflow.amount.certainty.value})",
                cashflow_id=cid,
                field="amount",
            )
        )
    if cashflow.status is CashFlowStatus.SETTLED and not cashflow.amount.is_resolved:
        issues.append(
            ValidationIssue(
                code="SETTLED_WITHOUT_RESOLVED_AMOUNT",
                category=ValidationCategory.MONETARY,
                severity=ValidationSeverity.ERROR,
                message="CashFlow marked SETTLED cannot have an unresolved amount",
                cashflow_id=cid,
                field="status",
            )
        )
    if (
        check_component_sum
        and cashflow.components
        and cashflow.amount.has_value
        and cashflow.amount.value is not None
        and cashflow.signed_amount is not None
    ):
        comp_sum = sum((c.signed_amount for c in cashflow.components), _ZERO)
        if comp_sum != cashflow.signed_amount:
            issues.append(
                ValidationIssue(
                    code="COMPONENT_SUM_MISMATCH",
                    category=ValidationCategory.MONETARY,
                    severity=ValidationSeverity.WARNING,
                    message=(
                        f"Component signed sum ({comp_sum}) differs from cashflow signed_amount "
                        f"({cashflow.signed_amount})"
                    ),
                    cashflow_id=cid,
                    field="components",
                )
            )

    # 4. Contractual checks
    if require_parties and (cashflow.payer is None or cashflow.receiver is None):
        issues.append(
            ValidationIssue(
                code="MISSING_PARTIES",
                category=ValidationCategory.CONTRACTUAL,
                severity=ValidationSeverity.ERROR,
                message="Both payer and receiver are required",
                cashflow_id=cid,
                field="payer",
            )
        )
    if cashflow.payer is not None and cashflow.receiver is not None:
        if cashflow.payer.party_id == cashflow.receiver.party_id:
            issues.append(
                ValidationIssue(
                    code="SELF_PAYMENT",
                    category=ValidationCategory.CONTRACTUAL,
                    severity=ValidationSeverity.WARNING,
                    message=f"payer and receiver share identical party_id ({cashflow.payer.party_id})",
                    cashflow_id=cid,
                    field="payer",
                )
            )
    if (
        cashflow.metadata.settlement_method is SettlementMethod.CLEARING_HOUSE
        and cashflow.metadata.netting_eligibility is NettingEligibility.BILATERAL_ONLY
    ):
        issues.append(
            ValidationIssue(
                code="CLEARING_BILATERAL_CONFLICT",
                category=ValidationCategory.CONTRACTUAL,
                severity=ValidationSeverity.ERROR,
                message="CLEARING_HOUSE settlement cannot carry BILATERAL_ONLY netting eligibility",
                cashflow_id=cid,
                field="metadata.netting_eligibility",
            )
        )

    return CashFlowValidationReport(issues=tuple(issues))


def validate_cashflows(
    cashflows: Sequence[CashFlow],
    *,
    require_parties: bool = False,
    require_payment_date: bool = False,
    require_determined: bool = False,
    check_unique_ids: bool = True,
) -> CashFlowValidationReport:
    """Validate a sequence of cashflows including duplicate-ID detection."""
    issues: list[ValidationIssue] = []
    seen: set[CashFlowId] = set()
    for cf in cashflows:
        if check_unique_ids:
            if cf.cashflow_id in seen:
                issues.append(
                    ValidationIssue(
                        code="DUPLICATE_CASHFLOW_ID",
                        category=ValidationCategory.STRUCTURAL,
                        severity=ValidationSeverity.ERROR,
                        message=f"Duplicate cashflow_id {cf.cashflow_id} in collection",
                        cashflow_id=cf.cashflow_id,
                        field="cashflow_id",
                    )
                )
            seen.add(cf.cashflow_id)
        rep = validate_cashflow(
            cf,
            require_parties=require_parties,
            require_payment_date=require_payment_date,
            require_determined=require_determined,
        )
        issues.extend(rep.issues)
    return CashFlowValidationReport(issues=tuple(issues))
