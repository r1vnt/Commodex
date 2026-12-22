"""Cross-record consistency checks for settlement conventions, obligations and results.

Record constructors already validate individual fields. These checks look
*across* records: whether a convention's rules agree with each other, whether
a result's instructions and adjustments point at obligations that exist,
whether obligations carry the producing convention's reference, and whether a
cash method produced a physical delivery.

``validate_*`` functions return every issue found, so a batch can be audited
in one pass. ``check_*`` functions raise :class:`SettlementValidationError`
when any issue has ``error`` severity. Warnings flag patterns that are legal
but worth a look, such as an adjustment that corrects an obligation from an
earlier settlement.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from ..exceptions import ConventionValidationError
from .enums import SettlementEvent, SettlementMethod
from .types import (
    PhysicalObligation,
    SettlementConvention,
    SettlementObligation,
    SettlementResult,
)

__all__ = [
    "IssueSeverity",
    "SettlementValidationError",
    "SettlementValidationIssue",
    "check_convention",
    "check_result",
    "validate_convention",
    "validate_obligations",
    "validate_result",
]

_CASH_METHODS = frozenset({SettlementMethod.CASH, SettlementMethod.NET_CASH, SettlementMethod.GROSS_CASH})
_NET_METHODS = frozenset({SettlementMethod.NET_CASH, SettlementMethod.NET_PHYSICAL})
_PROVISIONAL_EVENTS = frozenset({SettlementEvent.PROVISIONAL_SETTLEMENT, SettlementEvent.TRUE_UP})


class IssueSeverity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class SettlementValidationIssue:
    """One finding. ``subject_id`` names the convention, obligation or instruction."""

    code: str
    message: str
    severity: IssueSeverity = IssueSeverity.ERROR
    subject_id: str | None = None

    @property
    def is_error(self) -> bool:
        return self.severity is IssueSeverity.ERROR


class SettlementValidationError(ConventionValidationError):
    """Raised by ``check_*`` when a settlement record has error-severity issues."""

    default_code = "CONV_SET_VAL_001"

    def __init__(self, issues: Iterable[SettlementValidationIssue], **kwargs: object) -> None:
        self.issues: tuple[SettlementValidationIssue, ...] = tuple(issues)
        errors = [i for i in self.issues if i.is_error]
        message = "; ".join(f"[{i.code}] {i.message}" for i in errors) or "Settlement validation failed"
        super().__init__(message, **kwargs)  # type: ignore[arg-type]


def _issue(code: str, message: str, subject: object = None, *, warning: bool = False) -> SettlementValidationIssue:
    return SettlementValidationIssue(
        code, message,
        IssueSeverity.WARNING if warning else IssueSeverity.ERROR,
        None if subject is None else str(subject),
    )


# ---------------------------------------------------------------------------
# Conventions
# ---------------------------------------------------------------------------


def validate_convention(convention: SettlementConvention) -> tuple[SettlementValidationIssue, ...]:
    """Check that a convention's method, flags, event and rules agree."""
    if not isinstance(convention, SettlementConvention):
        raise TypeError("Expected SettlementConvention")
    cid = convention.convention_id
    issues: list[SettlementValidationIssue] = []

    if convention.method in _NET_METHODS and not convention.allow_netting:
        issues.append(_issue("net_without_permission",
                             f"Method {convention.method.value} requires allow_netting=True", cid))
    if convention.event in _PROVISIONAL_EVENTS and not convention.allow_provisional:
        issues.append(_issue("provisional_not_allowed",
                             f"Event {convention.event.value} requires allow_provisional=True", cid))
    if convention.method not in _CASH_METHODS and convention.method is not SettlementMethod.OPTIONAL \
            and convention.quantity_rule is None:
        issues.append(_issue("missing_quantity_rule",
                             f"{convention.method.value} settlement has no quantity_rule", cid, warning=True))

    price, ccy = convention.price_rule, convention.currency_rule
    if ccy is not None:
        quote = ccy.quote_currency or ccy.settlement_currency
        if ccy.quote_currency and ccy.quote_currency != ccy.settlement_currency and not ccy.fx_benchmark_id:
            issues.append(_issue(
                "fx_reference_missing",
                f"Quote currency {ccy.quote_currency} differs from settlement currency "
                f"{ccy.settlement_currency} without an fx_benchmark_id", cid))
        if price is not None and price.currency is not None and price.currency != quote:
            issues.append(_issue(
                "price_currency_mismatch",
                f"Price rule currency {price.currency} differs from the quote currency {quote}", cid))
    if price is not None and price.calendar_id and convention.calendar_id \
            and price.calendar_id != convention.calendar_id:
        issues.append(_issue(
            "calendar_mismatch",
            f"Price rule calendar {price.calendar_id} differs from settlement calendar "
            f"{convention.calendar_id}", cid, warning=True))
    return tuple(issues)


def check_convention(convention: SettlementConvention) -> None:
    issues = validate_convention(convention)
    if any(i.is_error for i in issues):
        raise SettlementValidationError(issues, convention_id=convention.convention_id)


# ---------------------------------------------------------------------------
# Obligations and results
# ---------------------------------------------------------------------------


def validate_obligations(obligations: Iterable[SettlementObligation]) -> tuple[SettlementValidationIssue, ...]:
    """Check a set of obligations for duplicate ids and self-settlement."""
    items = tuple(obligations)
    if not all(isinstance(ob, SettlementObligation) for ob in items):
        raise TypeError("Expected SettlementObligation instances")
    issues = [
        _issue("duplicate_obligation_id", f"Obligation id {oid!r} appears {n} times", oid)
        for oid, n in sorted(Counter(ob.obligation_id for ob in items).items()) if n > 1
    ]
    issues += [
        _issue("self_settlement", f"{ob.payer_id!r} is both payer and receiver", ob.obligation_id)
        for ob in items if ob.payer_id == ob.receiver_id
    ]
    return tuple(issues)


def validate_result(result: SettlementResult) -> tuple[SettlementValidationIssue, ...]:
    """Check that a result's obligations, instructions and adjustments are coherent."""
    if not isinstance(result, SettlementResult):
        raise TypeError("Expected SettlementResult")
    issues = list(validate_obligations(result.obligations))
    ids = {ob.obligation_id for ob in result.obligations}
    ref = result.reference

    for ob in result.obligations:
        if ob.reference != ref:
            issues.append(_issue(
                "foreign_obligation",
                f"Obligation references {ob.convention_id}@{ob.reference_version}, "
                f"result is {ref.convention_id}@{ref.version}", ob.obligation_id))
        if ob.due_date < result.settlement_date:
            issues.append(_issue(
                "due_before_settlement",
                f"Due {ob.due_date.isoformat()} precedes settlement date "
                f"{result.settlement_date.isoformat()}", ob.obligation_id, warning=True))

    if result.method in _CASH_METHODS:
        issues += [
            _issue("physical_in_cash_settlement",
                   f"{result.method.value} settlement contains a physical delivery", ob.obligation_id)
            for ob in result.obligations if isinstance(ob, PhysicalObligation)
        ]

    for ins in result.instructions:
        if ins.obligation_id not in ids:
            issues.append(_issue("dangling_instruction",
                                 f"Instruction targets unknown obligation {ins.obligation_id!r}",
                                 ins.instruction_id))
        if ins.reference != ref:
            issues.append(_issue("foreign_instruction",
                                 f"Instruction references {ins.convention_id}@{ins.reference_version}",
                                 ins.instruction_id))
    for adj in result.adjustments:
        if adj.reference_obligation_id is not None and adj.reference_obligation_id not in ids:
            issues.append(_issue(
                "external_adjustment_target",
                f"Adjustment targets {adj.reference_obligation_id!r}, not an obligation in this result "
                "(expected for corrections of earlier settlements)", adj.adjustment_id, warning=True))

    if result.event is SettlementEvent.PROVISIONAL_SETTLEMENT and not result.is_provisional:
        issues.append(_issue("provisional_flag", "Provisional settlement event with is_provisional=False",
                             result.convention_id))
    if result.election is not None and result.method is SettlementMethod.OPTIONAL:
        issues.append(_issue("unresolved_election",
                             "Result carries an election but its method is still OPTIONAL",
                             result.election.election_id))
    return tuple(issues)


def check_result(result: SettlementResult) -> None:
    issues = validate_result(result)
    if any(i.is_error for i in issues):
        raise SettlementValidationError(issues, convention_id=result.convention_id)
