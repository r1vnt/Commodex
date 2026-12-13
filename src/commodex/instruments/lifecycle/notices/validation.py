"""Validation of supplied contractual and exchange notices (Section 8.3)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .notice_windows import NoticeWindowSpec, is_notice_window_open
from .types import NoticeRecord, NoticeStatus, NoticeType

__all__ = (
    "NoticeValidationIssue",
    "NoticeValidationResult",
    "validate_notice",
)


@dataclass(frozen=True, slots=True)
class NoticeValidationIssue:
    """Single diagnostic finding for a :class:`NoticeRecord`."""

    code: str
    message: str
    notice_id: str | None = None


@dataclass(frozen=True, slots=True)
class NoticeValidationResult:
    """Aggregate notice validation outcome."""

    notice_id: str
    issues: tuple[NoticeValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def raise_if_invalid(self) -> None:
        if self.issues:
            summary = "; ".join(f"[{i.code}] {i.message}" for i in self.issues)
            raise ValueError(f"Notice {self.notice_id!r} validation failed: {summary}")


def validate_notice(
    notice: NoticeRecord,
    *,
    window_spec: NoticeWindowSpec | None = None,
    required_documents: Iterable[str] = (),
    permitted_settlement_methods: Iterable[str] = (),
) -> NoticeValidationResult:
    """Validate structural, window, documentary, and election rules on ``notice``."""
    if not isinstance(notice, NoticeRecord):
        raise TypeError("notice must be a NoticeRecord")
    nid = str(notice.notice_id)
    issues: list[NoticeValidationIssue] = []

    if window_spec is not None:
        if notice.instrument_id != window_spec.instrument_id:
            issues.append(
                NoticeValidationIssue(
                    code="LC_NOTICE_INSTRUMENT_MISMATCH",
                    message=(
                        f"Notice targets {notice.instrument_id!r}, expected {window_spec.instrument_id!r}"
                    ),
                    notice_id=nid,
                )
            )
        if not is_notice_window_open(window_spec, notice.notice_at):
            issues.append(
                NoticeValidationIssue(
                    code="LC_NOTICE_OUTSIDE_WINDOW",
                    message=f"Notice time {notice.notice_at!r} is outside notice window {window_spec.window_id!r}",
                    notice_id=nid,
                )
            )

    if notice.notice_type in {NoticeType.INTENTION_TO_DELIVER, NoticeType.DELIVERY_NOTICE}:
        if notice.quantity is None:
            issues.append(
                NoticeValidationIssue(
                    code="LC_NOTICE_MISSING_QUANTITY",
                    message=f"{notice.notice_type.value} requires a positive quantity",
                    notice_id=nid,
                )
            )

    if notice.notice_type is NoticeType.CASH_SETTLEMENT_ELECTION:
        if not notice.settlement_method:
            issues.append(
                NoticeValidationIssue(
                    code="LC_NOTICE_MISSING_ELECTION_METHOD",
                    message="Settlement election notice requires settlement_method",
                    notice_id=nid,
                )
            )
        else:
            permitted = {m.strip().lower() for m in permitted_settlement_methods}
            if permitted and notice.settlement_method.lower() not in permitted:
                issues.append(
                    NoticeValidationIssue(
                        code="LC_NOTICE_INELIGIBLE_SETTLEMENT_METHOD",
                        message=f"Elected method {notice.settlement_method!r} is not in permitted methods {sorted(permitted)}",
                        notice_id=nid,
                    )
                )

    if notice.notice_type is NoticeType.DOCUMENTARY_NOTICE and not notice.document_references:
        issues.append(
            NoticeValidationIssue(
                code="LC_NOTICE_MISSING_DOCUMENTS",
                message="Documentary notice requires at least one document_reference",
                notice_id=nid,
            )
        )

    req_docs = tuple(required_documents)
    if req_docs:
        present = set(notice.document_references)
        missing = [doc for doc in req_docs if doc not in present]
        if missing:
            issues.append(
                NoticeValidationIssue(
                    code="LC_NOTICE_MISSING_REQUIRED_DOCS",
                    message=f"Missing required document references: {', '.join(missing)}",
                    notice_id=nid,
                )
            )

    if notice.status is NoticeStatus.REJECTED and not notice.reason.strip():
        issues.append(
            NoticeValidationIssue(
                code="LC_NOTICE_REJECTED_WITHOUT_REASON",
                message="Rejected notice must record a rejection reason",
                notice_id=nid,
            )
        )

    return NoticeValidationResult(notice_id=nid, issues=tuple(issues))
