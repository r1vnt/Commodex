"""Contractual disruption and contingency policy specifications."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.settlement.exceptions_policy import (
    DisruptionResponseAction,
    DisruptionRule,
    SettlementDisruptionType,
    SettlementExceptionsPolicy,
)
from ..identifiers import _text

__all__ = [
    "DisruptionPolicySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class DisruptionPolicySpecification:
    """Declarative contractual contingency and disruption policy reference.

    Represents applicable disruption categories and contractual status responses
    without acting as a legal interpretation engine.
    """

    covered_disruptions: tuple[SettlementDisruptionType, ...] = (
        SettlementDisruptionType.FORCE_MAJEURE,
        SettlementDisruptionType.MISSING_BENCHMARK,
        SettlementDisruptionType.DELIVERY_SHORTFALL,
    )
    default_action: DisruptionResponseAction | str = DisruptionResponseAction.REQUIRE_CONTRACTUAL_RESOLUTION
    rules: tuple[DisruptionRule, ...] = ()
    exceptions_policy: SettlementExceptionsPolicy | None = None
    force_majeure_notice_days: int | None = None
    prolonged_disruption_termination_days: int | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        disruptions = tuple(dict.fromkeys(SettlementDisruptionType(d) for d in self.covered_disruptions))
        if not disruptions:
            raise ValueError("covered_disruptions must contain at least one SettlementDisruptionType")
        object.__setattr__(self, "covered_disruptions", disruptions)
        object.__setattr__(self, "default_action", DisruptionResponseAction(self.default_action))
        rule_tuple = tuple(self.rules)
        if any(not isinstance(r, DisruptionRule) for r in rule_tuple):
            raise TypeError("rules must contain DisruptionRule instances")
        object.__setattr__(self, "rules", rule_tuple)
        if self.exceptions_policy is not None and not isinstance(
            self.exceptions_policy, SettlementExceptionsPolicy
        ):
            raise TypeError("exceptions_policy must be a SettlementExceptionsPolicy")

        for days_attr in ("force_majeure_notice_days", "prolonged_disruption_termination_days"):
            val = getattr(self, days_attr)
            if val is not None:
                if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                    raise ValueError(f"{days_attr} must be a positive integer")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
