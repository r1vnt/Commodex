"""Injection, withdrawal, and round-trip efficiency conventions for storage payoffs (Section 21.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = ("StorageEfficiencySpec",)


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageEfficiencySpec:
    """Injection (charging) efficiency ``eta_in`` and withdrawal (discharging) efficiency ``eta_out`` in ``(0, 1]``."""

    injection_efficiency: Decimal = Decimal("1")
    withdrawal_efficiency: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        ein = _exact_decimal(self.injection_efficiency, "injection_efficiency")
        eout = _exact_decimal(self.withdrawal_efficiency, "withdrawal_efficiency")
        if ein <= Decimal("0") or ein > Decimal("1"):
            raise ValueError(f"injection_efficiency must lie in (0, 1] (got {ein})")
        if eout <= Decimal("0") or eout > Decimal("1"):
            raise ValueError(f"withdrawal_efficiency must lie in (0, 1] (got {eout})")
        object.__setattr__(self, "injection_efficiency", ein)
        object.__setattr__(self, "withdrawal_efficiency", eout)

    @property
    def round_trip_efficiency(self) -> Decimal:
        return self.injection_efficiency * self.withdrawal_efficiency
