"""Storage injection / charging rate constraints and feasibility checks (Section 21.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "InjectionConstraintSpec",
    "InjectionCheckResult",
    "check_injection_feasibility",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InjectionConstraintSpec:
    """Per-period injection / charging rate bounds."""

    max_injection_rate: Decimal
    min_injection_rate: Decimal = Decimal("0")
    allow_simultaneous_withdrawal: bool = False

    def __post_init__(self) -> None:
        mx = _exact_decimal(self.max_injection_rate, "max_injection_rate")
        mn = _exact_decimal(self.min_injection_rate, "min_injection_rate")
        if mn < Decimal("0") or mx < mn:
            raise ValueError(f"Invalid injection bounds [{mn}, {mx}]")
        object.__setattr__(self, "max_injection_rate", mx)
        object.__setattr__(self, "min_injection_rate", mn)


@dataclass(frozen=True, slots=True, kw_only=True)
class InjectionCheckResult:
    is_feasible: bool
    effective_max: Decimal
    breach_magnitude: Decimal = Decimal("0")
    violations: tuple[str, ...] = ()


def check_injection_feasibility(
    q_in: Decimal,
    q_out: Decimal,
    spec: InjectionConstraintSpec,
    *,
    effective_max_override: Decimal | None = None,
    availability_factor: Decimal = Decimal("1"),
) -> InjectionCheckResult:
    qi = _exact_decimal(q_in, "q_in")
    qo = _exact_decimal(q_out, "q_out")
    avail = _exact_decimal(availability_factor, "availability_factor")
    if avail < Decimal("0") or avail > Decimal("1"):
        raise ValueError(f"availability_factor must lie in [0, 1] (got {avail})")

    base_max = spec.max_injection_rate if effective_max_override is None else min(spec.max_injection_rate, effective_max_override)
    eff_max = base_max * avail
    violations: list[str] = []
    breach = Decimal("0")

    if qi > eff_max:
        breach = qi - eff_max
        violations.append(f"INJECTION_RATE_EXCEEDED: q_in={qi} > {eff_max}")
    if qi > Decimal("0") and qi < spec.min_injection_rate:
        violations.append(f"BELOW_MIN_INJECTION_RATE: q_in={qi} < {spec.min_injection_rate}")
    if qi > Decimal("0") and qo > Decimal("0") and not spec.allow_simultaneous_withdrawal:
        violations.append("SIMULTANEOUS_INJECTION_AND_WITHDRAWAL_DISALLOWED")

    return InjectionCheckResult(
        is_feasible=(len(violations) == 0),
        effective_max=eff_max,
        breach_magnitude=breach,
        violations=tuple(violations),
    )
