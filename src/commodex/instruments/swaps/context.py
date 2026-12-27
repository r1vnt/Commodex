"""The context a swap resolution runs in: a knowledge cutoff, providers and a missing-data policy.

``SwapContext`` extends the shared ``InstrumentResolutionContext``. ``as_of``
is the knowledge cutoff; ``cutoff`` gives it as a datetime. ``effective_at``
is the time evaluated and defaults to the cutoff. Every provider is optional
and must satisfy its protocol in ``swaps.protocols``; records supplied
directly in the resolution inputs take priority.

``missing_data_policy`` is the shared ``base.observations.MissingDataPolicy``.
The contract's own fallback terms always apply first, because they are terms;
the policy only governs what happens to data still missing after them:

=================  ==========================================================================
``DEFER``          (default) leave it unresolved and show no estimate
``PROVISIONAL``    leave it unresolved, and show running averages and provisional leg
                   amounts on each period, as information only: never netted or paid
``FALLBACK``       hand days the contract's fallback sequence leaves empty to the
                   calculation agent provider, as the last step of that sequence
``FAIL``           raise when a requirement due by the cutoff is unmet
=================  ==========================================================================

``CARRY_FORWARD`` and ``CUSTOM`` are refused: carrying a price forward is not
a swap fixing unless the contract's fallback terms say so (postponement), and
a custom treatment is a replaced resolution step, not a policy value.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..base.context import InstrumentResolutionContext
from ..base.observations import MissingDataPolicy
from .exceptions import SwapValidationError

__all__ = ["SUPPORTED_POLICIES", "MissingDataPolicy", "SwapContext"]

SUPPORTED_POLICIES = frozenset({MissingDataPolicy.DEFER, MissingDataPolicy.PROVISIONAL, MissingDataPolicy.FALLBACK,
                                MissingDataPolicy.FAIL})

_PROVIDERS = {
    "fixing_provider": "FixingProvider",
    "pinned_contract_provider": "PinnedContractProvider",
    "volume_provider": "VolumeProvider",
    "election_provider": "ElectionProvider",
    "calculation_agent_provider": "CalculationAgentProvider",
    "termination_amount_provider": "TerminationAmountProvider",
    "collateral_record_provider": "CollateralRecordProvider",
    "history_provider": "SwapHistoryProvider",
    "payment_provider": "SwapPaymentProvider",
}


def _aware(value, name):
    if value is not None and (not isinstance(value, datetime) or value.utcoffset() is None):
        raise SwapValidationError(f"{name} must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapContext(InstrumentResolutionContext):
    """Knowledge cutoff, providers, calendar and the missing-data policy for one resolution."""

    effective_at: datetime | None = None
    fixing_provider: Any = None
    pinned_contract_provider: Any = None
    volume_provider: Any = None
    election_provider: Any = None
    calculation_agent_provider: Any = None
    termination_amount_provider: Any = None
    collateral_record_provider: Any = None
    history_provider: Any = None
    payment_provider: Any = None
    calendar: Any = None  # the payment and schedule calendar passed to period generation
    missing_data_policy: MissingDataPolicy = MissingDataPolicy.DEFER

    def __post_init__(self):
        if self.as_of is None:
            raise SwapValidationError("A swap context needs a knowledge cutoff as_of")
        if isinstance(self.as_of, datetime):
            _aware(self.as_of, "as_of")
        _aware(self.effective_at, "effective_at")
        super(SwapContext, self).__post_init__()
        cutoff = self.as_of.value
        if self.effective_at is None:
            object.__setattr__(self, "effective_at", cutoff)
        elif self.effective_at > cutoff:
            raise SwapValidationError("effective_at cannot be after the knowledge cutoff as_of")
        if self.effective_date is None:
            object.__setattr__(self, "effective_date", self.effective_at.date())
        try:
            policy = MissingDataPolicy(self.missing_data_policy)
        except ValueError:
            raise SwapValidationError(f"Unknown missing-data policy {self.missing_data_policy!r}") from None
        if policy not in SUPPORTED_POLICIES:
            raise SwapValidationError(
                f"Swaps do not support the {policy.value} policy; use one of "
                f"{sorted(p.value for p in SUPPORTED_POLICIES)}, or state the treatment in the fallback terms")
        object.__setattr__(self, "missing_data_policy", policy)
        from . import protocols
        for name, protocol in _PROVIDERS.items():
            value = getattr(self, name)
            if value is not None and not isinstance(value, getattr(protocols, protocol)):
                raise SwapValidationError(f"{name} must satisfy {protocol}")

    @property
    def cutoff(self) -> datetime:
        return self.as_of.value

    def knows(self, received_at: datetime | None) -> bool:
        return received_at is not None and received_at <= self.cutoff

    @property
    def providers(self) -> dict[str, object]:
        return {name: getattr(self, name) for name in _PROVIDERS if getattr(self, name) is not None}

    @property
    def shows_estimates(self) -> bool:
        return self.missing_data_policy is MissingDataPolicy.PROVISIONAL
