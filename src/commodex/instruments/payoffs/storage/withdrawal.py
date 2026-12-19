"""Storage withdrawal / discharging rate constraints and feasibility checks (Section 21.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "WithdrawalConstraintSpec",
    "WithdrawalCheckResult",
    "check_withdrawal_feasibility",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WithdrawalConstraintSpec:
    """Per-period withdrawal / discharging rate bounds."""

    max_withdrawal_rate: Decimal
    min_withdrawal_rate: Decimal = Decimal("0")
    allow_simultaneous_injection: bool = False

    def __post_init__(self) -> None:
        mx = _exact_decimal(self.max_withdrawal_rate, "max_withdrawal_rate")
        mn = _exact_decimal(self.min_withdrawal_rate, "min_withdrawal_rate")
        if mn < Decimal("0") or mx < mn:
            raise ValueError(f"Invalid withdrawal bounds [{mn}, {mx}]")
        object.__setattr__(self, "max_withdrawal_rate", mx)
        object.__setattr__(self, "min_withdrawal_rate", mn)


@dataclass(frozen=True, slots=True, kw_only=True)
class WithdrawalCheckResult:
    is_feasible: bool
    effective_max: Decimal
    breach_magnitude: Decimal = Decimal("0")
    violations: tuple[str, ...] = ()


def check_withdrawal_feasibility(
    q_in: Decimal,
    q_out: Decimal,
    spec: WithdrawalConstraintSpec,
    *,
    effective_max_override: Decimal | None = None,
    availability_factor: Decimal = Decimal("1"),
) -> WithdrawalCheckResult:
    qi = _exact_decimal(q_in, "q_in")
    qo = _exact_decimal(q_out, "q_out")
    avail = _exact_decimal(availability_factor, "availability_factor")
    if avail < Decimal("0") or avail > Decimal("1"):
        raise ValueError(f"availability_factor must lie in [0, 1] (got {avail})")

    base_max = spec.max_withdrawal_rate if effective_max_override is None else min(spec.max_withdrawal_rate, effective_max_override)
    eff_max = base_max * avail
    violations: list[str] = []
    breach = Decimal("0")

    if qo > eff_max:
        breach = qo - eff_max
        violations.append(f"WITHDRAWAL_RATE_EXCEEDED: q_out={qo} > {eff_max}")
    if qo > Decimal("0") and qo < spec.min_withdrawal_rate:
        violations.append(f"BELOW_MIN_WITHDRAWAL_RATE: q_out={qo} < {spec.min_withdrawal_rate}")
    if qi > Decimal("0") and qo > Decimal("0") and not spec.allow_simultaneous_injection:
        violations.append("SIMULTANEOUS_INJECTION_AND_WITHDRAWAL_DISALLOWED")

    return WithdrawalCheckResult(
        is_feasible=(len(violations) == 0),
        effective_max=eff_max,
        breach_magnitude=breach,
        violations=tuple(violations),
    )
