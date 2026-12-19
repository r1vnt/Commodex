"""State-dependent injection and withdrawal ratchet limits as a function of inventory fill level (Section 21.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "InventoryRatchetBand",
    "StorageRatchetSchedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryRatchetBand:
    """State-dependent rate caps applicable when inventory fill fraction lies in ``[min_fill_fraction, max_fill_fraction]``."""

    min_fill_fraction: Decimal  # in [0, 1]
    max_fill_fraction: Decimal  # in [0, 1]
    max_injection_rate: Decimal
    max_withdrawal_rate: Decimal

    def __post_init__(self) -> None:
        lo = _exact_decimal(self.min_fill_fraction, "min_fill_fraction")
        hi = _exact_decimal(self.max_fill_fraction, "max_fill_fraction")
        if lo < Decimal("0") or hi > Decimal("1") or lo > hi:
            raise ValueError(f"Ratchet fill fraction band [{lo}, {hi}] must lie inside [0, 1]")
        mi = _exact_decimal(self.max_injection_rate, "max_injection_rate")
        mw = _exact_decimal(self.max_withdrawal_rate, "max_withdrawal_rate")
        if mi < Decimal("0") or mw < Decimal("0"):
            raise ValueError("Ratchet rates must be >= 0")
        object.__setattr__(self, "min_fill_fraction", lo)
        object.__setattr__(self, "max_fill_fraction", hi)
        object.__setattr__(self, "max_injection_rate", mi)
        object.__setattr__(self, "max_withdrawal_rate", mw)

    def contains(self, fill_fraction: Decimal) -> bool:
        return self.min_fill_fraction <= fill_fraction <= self.max_fill_fraction


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageRatchetSchedule:
    """Collection of inventory-dependent injection/withdrawal ratchet bands (e.g. gas cavern pressure curves)."""

    bands: tuple[InventoryRatchetBand, ...]

    def __post_init__(self) -> None:
        bs = tuple(self.bands)
        if not bs:
            raise ValueError("StorageRatchetSchedule requires at least one InventoryRatchetBand")
        for b in bs:
            if not isinstance(b, InventoryRatchetBand):
                raise TypeError("All bands must be InventoryRatchetBand instances")
        object.__setattr__(self, "bands", bs)

    def limits_for_inventory(
        self,
        inventory_level: Decimal,
        *,
        min_inventory: Decimal = Decimal("0"),
        max_inventory: Decimal,
    ) -> tuple[Decimal, Decimal]:
        """Return ``(max_injection_rate, max_withdrawal_rate)`` for current ``inventory_level``."""
        inv = _exact_decimal(inventory_level, "inventory_level")
        imin = _exact_decimal(min_inventory, "min_inventory")
        imax = _exact_decimal(max_inventory, "max_inventory")
        usable = imax - imin
        if usable <= Decimal("0"):
            raise ValueError("Working storage capacity (max_inventory - min_inventory) must be > 0")
        fill = max(Decimal("0"), min(Decimal("1"), (inv - imin) / usable))
        for band in self.bands:
            if band.contains(fill):
                return band.max_injection_rate, band.max_withdrawal_rate
        raise ValueError(f"No ratchet band covers inventory fill fraction {fill}")
