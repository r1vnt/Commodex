"""Shared immutable base and external claim-eligibility guards for insurance/parametric payoffs (Section 27).

Actual insurance claim eligibility and legal classification remain strictly external decisions.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import RoundingConfig, _normalize_ccy, validate_contract_multiplier
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide

__all__ = (
    "ExternalClaimEligibility",
    "resolve_external_claim_eligibility",
    "BaseInsurancePayoff",
)

_ZERO = Decimal("0")


class ExternalClaimEligibility(StrEnum):
    """Externally supplied insurance claim eligibility determination (never inferred by Payoffs)."""

    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    PENDING = "pending"


def resolve_external_claim_eligibility(
    context: Any,
    eligibility_key: str | None,
) -> tuple[ExternalClaimEligibility, str | None]:
    """Resolve external claim eligibility; returns ``(ELIGIBLE, None)`` if no key is configured."""
    if eligibility_key is None:
        return ExternalClaimEligibility.ELIGIBLE, None
    raw: Any = None
    if isinstance(context, Mapping):
        raw = context.get(eligibility_key)
    elif context is not None:
        if hasattr(context, "get_observation_value"):
            val, ok, _ = context.get_observation_value(eligibility_key)
            if ok:
                raw = val
        if raw is None:
            params = getattr(context, "contractual_parameters", None)
            if params is not None:
                raw = params.get(eligibility_key)
    if raw is None:
        return ExternalClaimEligibility.PENDING, eligibility_key
    status = raw if isinstance(raw, ExternalClaimEligibility) else ExternalClaimEligibility(str(raw))
    return status, (eligibility_key if status is ExternalClaimEligibility.PENDING else None)


@dataclass(frozen=True, kw_only=True)
class BaseInsurancePayoff(NonLinearPayoff):
    """Common immutable base for indemnity, parametric, crop, and interruption payoffs (Section 27)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.SCALAR, PayoffCapability.CONDITIONAL}
    )

    currency: str
    claim_eligibility_key: str | None = None
    coinsurance_share: Decimal = Decimal("1")  # Fraction in (0, 1] paid by protection provider
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER  # HOLDER = protection buyer (+1), WRITER = seller (-1)
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if self.claim_eligibility_key is not None:
            object.__setattr__(self, "claim_eligibility_key", _text(self.claim_eligibility_key, "claim_eligibility_key"))
        cs = _exact_decimal(self.coinsurance_share, "coinsurance_share")
        if cs <= _ZERO or cs > Decimal("1"):
            raise ValueError(f"coinsurance_share must lie in (0, 1] (got {cs})")
        object.__setattr__(self, "coinsurance_share", cs)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
