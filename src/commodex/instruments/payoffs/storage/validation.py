"""Structural validation for storage payoffs (Section 21)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseStoragePayoff, StorageContractMode

__all__ = (
    "StorageValidationIssue",
    "StorageValidationReport",
    "validate_storage_payoff",
)


@dataclass(frozen=True, slots=True)
class StorageValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class StorageValidationReport:
    payoff_id: str
    issues: tuple[StorageValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def validate_storage_payoff(
    payoff: BaseStoragePayoff,
    *,
    raise_on_error: bool = False,
) -> StorageValidationReport:
    if not isinstance(payoff, BaseStoragePayoff):
        raise TypeError("payoff must be a BaseStoragePayoff")
    issues: list[StorageValidationIssue] = []

    if payoff.contract_mode is StorageContractMode.MERCHANT_MARGIN:
        for p in payoff.periods:
            if p.price_key is None and (p.injection_price_key is None or p.withdrawal_price_key is None):
                issues.append(
                    StorageValidationIssue(
                        "MISSING_MERCHANT_PRICE_KEY",
                        f"Period {p.period_id!r} in MERCHANT_MARGIN mode lacks price_key or injection/withdrawal price keys",
                    )
                )

    if payoff.terminal_spec is not None:
        if payoff.terminal_spec.target_min < payoff.min_inventory:
            issues.append(
                StorageValidationIssue(
                    "TERMINAL_MIN_BELOW_STORAGE_MIN",
                    "terminal_spec.target_min is below storage min_inventory",
                    severity="WARNING",
                )
            )
        if payoff.terminal_spec.target_max is not None and payoff.terminal_spec.target_max > payoff.max_inventory:
            issues.append(
                StorageValidationIssue(
                    "TERMINAL_MAX_ABOVE_STORAGE_MAX",
                    "terminal_spec.target_max exceeds storage max_inventory",
                )
            )

    report = StorageValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Storage payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
