"""Merchant storage margin payoff ``Pi = sum_t (P_out*q_out - P_in*q_in - C_t)`` (Section 21.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseStoragePayoff, StorageContractMode

__all__ = ("StorageMarginPayoff",)


@dataclass(frozen=True, kw_only=True)
class StorageMarginPayoff(BaseStoragePayoff):
    """Merchant storage payoff earning commodity trading spread minus storage/fuel fees plus explicit terminal handling."""

    contract_mode: StorageContractMode = StorageContractMode.MERCHANT_MARGIN

    def __post_init__(self) -> None:
        if self.contract_mode is not StorageContractMode.MERCHANT_MARGIN:
            raise ValueError("StorageMarginPayoff requires contract_mode=MERCHANT_MARGIN")
        super().__post_init__()
