"""Zero-denominator, near-zero, and negative-denominator policies for commodity ratio payoffs (Section 15).

Commodity prices can approach zero or turn negative (e.g. power, natural gas, crude storage stress),
causing ratio structures ``R = (a * S_1) / (b * S_2)`` to behave very differently from equity ratios.
This module enforces explicit contractual policies for zero and negative denominators and NEVER
performs automatic absolute-value transformations.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ..primitives.types import _exact_decimal

__all__ = (
    "ZeroDenominatorAction",
    "NegativeDenominatorAction",
    "DenominatorPolicy",
    "DenominatorEvaluation",
    "evaluate_ratio_quotient",
)


class ZeroDenominatorAction(StrEnum):
    """Explicit contractual handling when the scaled denominator ``b * S_2 == 0``."""

    ERROR = "error"
    INVALID = "invalid"
    UNRESOLVED = "unresolved"
    FALLBACK_VALUE = "fallback_value"


class NegativeDenominatorAction(StrEnum):
    """Explicit contractual handling when the scaled denominator ``b * S_2 < 0``.

    Deliberately omits any automatic absolute-value transformation: if negative denominators
    are permitted, ``ALLOW_SIGNED`` computes the exact algebraic signed quotient.
    """

    ERROR = "error"
    ALLOW_SIGNED = "allow_signed"
    INVALID = "invalid"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True, kw_only=True)
class DenominatorPolicy:
    """Contractual domain and denominator-safety policy for ratio evaluation (Section 15)."""

    zero_action: ZeroDenominatorAction = ZeroDenominatorAction.ERROR
    negative_action: NegativeDenominatorAction = NegativeDenominatorAction.ERROR
    zero_fallback_value: Decimal | None = None
    require_positive_numerator: bool = False
    require_positive_denominator: bool = False
    near_zero_threshold: Decimal | None = None

    def __post_init__(self) -> None:
        za = (
            self.zero_action
            if isinstance(self.zero_action, ZeroDenominatorAction)
            else ZeroDenominatorAction(str(self.zero_action))
        )
        na = (
            self.negative_action
            if isinstance(self.negative_action, NegativeDenominatorAction)
            else NegativeDenominatorAction(str(self.negative_action))
        )
        object.__setattr__(self, "zero_action", za)
        object.__setattr__(self, "negative_action", na)

        if self.zero_fallback_value is not None:
            object.__setattr__(
                self, "zero_fallback_value", _exact_decimal(self.zero_fallback_value, "zero_fallback_value")
            )
        if za is ZeroDenominatorAction.FALLBACK_VALUE and self.zero_fallback_value is None:
            raise ValueError("zero_action=FALLBACK_VALUE requires an explicit zero_fallback_value")

        if not isinstance(self.require_positive_numerator, bool):
            raise TypeError("require_positive_numerator must be a bool")
        if not isinstance(self.require_positive_denominator, bool):
            raise TypeError("require_positive_denominator must be a bool")

        if self.require_positive_denominator and na is NegativeDenominatorAction.ALLOW_SIGNED:
            raise ValueError(
                "Conflicting DenominatorPolicy: require_positive_denominator=True cannot be combined "
                "with negative_action=ALLOW_SIGNED"
            )

        if self.near_zero_threshold is not None:
            nz = _exact_decimal(self.near_zero_threshold, "near_zero_threshold")
            if nz <= Decimal("0"):
                raise ValueError(f"near_zero_threshold must be > 0 (got {nz})")
            object.__setattr__(self, "near_zero_threshold", nz)


@dataclass(frozen=True, slots=True, kw_only=True)
class DenominatorEvaluation:
    """Outcome of evaluating ``(a * S_1) / (b * S_2)`` under a :class:`DenominatorPolicy`."""

    is_valid: bool
    is_unresolved: bool = False
    ratio_value: Decimal | None = None
    scaled_numerator: Decimal | None = None
    scaled_denominator: Decimal | None = None
    near_zero_warning: bool = False
    diagnostics: tuple[str, ...] = ()


def evaluate_ratio_quotient(
    numerator: Decimal,
    denominator: Decimal,
    *,
    numerator_coeff: Decimal = Decimal("1"),
    denominator_coeff: Decimal = Decimal("1"),
    policy: DenominatorPolicy | None = None,
) -> DenominatorEvaluation:
    """Evaluate ``R = (a * S_1) / (b * S_2)`` strictly honouring ``policy``.

    Never applies automatic ``abs()`` to either numerator or denominator.
    """
    pol = policy if policy is not None else DenominatorPolicy()
    s1 = _exact_decimal(numerator, "numerator")
    s2 = _exact_decimal(denominator, "denominator")
    a = _exact_decimal(numerator_coeff, "numerator_coeff")
    b = _exact_decimal(denominator_coeff, "denominator_coeff")

    if a == Decimal("0"):
        raise ValueError("numerator_coeff cannot be zero")
    if b == Decimal("0"):
        raise ValueError("denominator_coeff cannot be zero")

    num = a * s1
    den = b * s2

    if pol.require_positive_numerator and num <= Decimal("0"):
        raise ValueError(
            f"Positive numerator domain restriction violated: scaled numerator {num} <= 0"
        )

    # Zero denominator check
    if den == Decimal("0"):
        if pol.zero_action is ZeroDenominatorAction.ERROR or pol.require_positive_denominator:
            raise ZeroDivisionError("Ratio denominator (b * S_2) is zero")
        if pol.zero_action is ZeroDenominatorAction.FALLBACK_VALUE:
            assert pol.zero_fallback_value is not None
            return DenominatorEvaluation(
                is_valid=True,
                ratio_value=pol.zero_fallback_value,
                scaled_numerator=num,
                scaled_denominator=den,
                near_zero_warning=True,
                diagnostics=("zero_denominator=fallback_value",),
            )
        if pol.zero_action is ZeroDenominatorAction.UNRESOLVED:
            return DenominatorEvaluation(
                is_valid=False,
                is_unresolved=True,
                ratio_value=None,
                scaled_numerator=num,
                scaled_denominator=den,
                near_zero_warning=True,
                diagnostics=("zero_denominator=unresolved",),
            )
        return DenominatorEvaluation(
            is_valid=False,
            is_unresolved=False,
            ratio_value=None,
            scaled_numerator=num,
            scaled_denominator=den,
            near_zero_warning=True,
            diagnostics=("zero_denominator=invalid",),
        )

    # Negative denominator check (NEVER apply abs(den)!)
    if den < Decimal("0"):
        if pol.require_positive_denominator or pol.negative_action is NegativeDenominatorAction.ERROR:
            raise ValueError(
                f"Negative ratio denominator ({den}) rejected under policy "
                f"(negative_action={pol.negative_action.value!r}, "
                f"require_positive_denominator={pol.require_positive_denominator})"
            )
        if pol.negative_action is NegativeDenominatorAction.UNRESOLVED:
            return DenominatorEvaluation(
                is_valid=False,
                is_unresolved=True,
                ratio_value=None,
                scaled_numerator=num,
                scaled_denominator=den,
                diagnostics=("negative_denominator=unresolved",),
            )
        if pol.negative_action is NegativeDenominatorAction.INVALID:
            return DenominatorEvaluation(
                is_valid=False,
                is_unresolved=False,
                ratio_value=None,
                scaled_numerator=num,
                scaled_denominator=den,
                diagnostics=("negative_denominator=invalid",),
            )

    # Exact signed algebraic division (no automatic absolute-value transformation)
    ratio = num / den
    near_zero = pol.near_zero_threshold is not None and abs(den) <= pol.near_zero_threshold
    diags: list[str] = []
    if den < Decimal("0"):
        diags.append("negative_denominator=allow_signed")
    if near_zero:
        diags.append(
            f"near_zero_denominator=true(|den|={format(abs(den).normalize(), 'f')})"
        )

    return DenominatorEvaluation(
        is_valid=True,
        ratio_value=ratio,
        scaled_numerator=num,
        scaled_denominator=den,
        near_zero_warning=near_zero,
        diagnostics=tuple(diags),
    )
