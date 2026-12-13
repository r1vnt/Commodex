"""Validation of trading lifecycle state and chronological invariants."""

from __future__ import annotations

from dataclasses import dataclass

from .trading_status import TradingLifecycleRecord, TradingLifecycleStatus, _compare_point

__all__ = (
    "TradingValidationIssue",
    "TradingValidationResult",
    "validate_trading_lifecycle",
)


@dataclass(frozen=True, slots=True)
class TradingValidationIssue:
    """Single validation diagnostic for a :class:`TradingLifecycleRecord`."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class TradingValidationResult:
    """Structured trading lifecycle validation report."""

    instrument_id: str
    issues: tuple[TradingValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def raise_if_invalid(self) -> None:
        if self.issues:
            summary = "; ".join(f"[{i.code}] {i.message}" for i in self.issues)
            raise ValueError(f"Trading lifecycle validation failed: {summary}")


def validate_trading_lifecycle(record: TradingLifecycleRecord) -> TradingValidationResult:
    """Validate chronological and structural consistency of ``record``."""
    if not isinstance(record, TradingLifecycleRecord):
        raise TypeError("record must be a TradingLifecycleRecord")
    issues: list[TradingValidationIssue] = []

    if record.first_trade_at is not None and record.last_trade_at is not None:
        if _compare_point(record.first_trade_at, record.last_trade_at) > 0:
            issues.append(
                TradingValidationIssue(
                    code="LC_TRADE_FTD_AFTER_LTD",
                    message=f"first_trade_at ({record.first_trade_at}) follows last_trade_at ({record.last_trade_at})",
                )
            )

    if record.holding_start is not None and record.holding_end is not None and record.holding_start > record.holding_end:
        issues.append(
            TradingValidationIssue(
                code="LC_TRADE_INVALID_HOLDING",
                message="holding_start cannot follow holding_end",
            )
        )

    if record.position_start is not None and record.position_end is not None and record.position_start > record.position_end:
        issues.append(
            TradingValidationIssue(
                code="LC_TRADE_INVALID_POSITION",
                message="position_start cannot follow position_end",
            )
        )

    if record.close_only_from is not None and record.last_trade_at is not None:
        if _compare_point(record.close_only_from, record.last_trade_at) > 0:
            issues.append(
                TradingValidationIssue(
                    code="LC_TRADE_CLOSE_ONLY_AFTER_LTD",
                    message="close_only_from cannot follow official last_trade_at",
                )
            )

    if record.status is TradingLifecycleStatus.TERMINATED and record.terminated_at is None:
        issues.append(
            TradingValidationIssue(
                code="LC_TRADE_MISSING_TERMINATED_AT",
                message="TERMINATED trading status requires terminated_at",
            )
        )

    for bdl in record.broker_close_out_deadlines:
        if record.last_trade_at is not None and _compare_point(bdl.deadline_at, record.last_trade_at) > 0:
            issues.append(
                TradingValidationIssue(
                    code="LC_TRADE_BROKER_AFTER_EXCHANGE_LTD",
                    message=(
                        f"Broker {bdl.broker_id!r} close-out deadline ({bdl.deadline_at}) "
                        f"cannot exceed official exchange last_trade_at ({record.last_trade_at})"
                    ),
                )
            )

    return TradingValidationResult(instrument_id=str(record.instrument_id), issues=tuple(issues))
