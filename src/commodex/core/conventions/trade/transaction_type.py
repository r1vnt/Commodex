"""Transaction type conventions (spot, forward, future, swap, option, spread)."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import TransactionType

__all__ = [
    "TransactionTypeConvention",
    "default_transaction_type_convention",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class TransactionTypeConvention:
    """Reusable commercial attributes associated with a transaction type."""

    transaction_type: TransactionType
    is_exchange_listed: bool = False
    is_derivative: bool = False
    is_physical: bool = False
    is_multi_leg: bool = False
    default_settlement_convention_id: str | None = None
    default_contract_convention_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        tx_type = TransactionType(self.transaction_type)
        for flag_name in ("is_exchange_listed", "is_derivative", "is_physical", "is_multi_leg"):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "transaction_type", tx_type)
        object.__setattr__(
            self,
            "default_settlement_convention_id",
            _opt_text(self.default_settlement_convention_id, "default_settlement_convention_id"),
        )
        object.__setattr__(
            self,
            "default_contract_convention_id",
            _opt_text(self.default_contract_convention_id, "default_contract_convention_id"),
        )


def default_transaction_type_convention(
    transaction_type: TransactionType | str,
    *,
    default_settlement_convention_id: str | None = None,
    default_contract_convention_id: str | None = None,
    is_physical: bool | None = None,
    notes: str = "",
) -> TransactionTypeConvention:
    """Create a standard :class:`TransactionTypeConvention` for common commodity trades."""
    tx = TransactionType(transaction_type)
    defaults: dict[TransactionType, tuple[bool, bool, bool, bool]] = {
        # (is_exchange_listed, is_derivative, is_physical, is_multi_leg)
        TransactionType.SPOT: (False, False, True, False),
        TransactionType.FORWARD: (False, True, True, False),
        TransactionType.FUTURE: (True, True, False, False),
        TransactionType.SWAP: (False, True, False, False),
        TransactionType.OPTION: (False, True, False, False),
        TransactionType.SPREAD: (False, True, False, True),
        TransactionType.PHYSICAL_SUPPLY: (False, False, True, False),
        TransactionType.EFRP: (True, True, True, True),
        TransactionType.CUSTOM: (False, False, False, False),
    }
    listed, deriv, phys, multi = defaults[tx]
    return TransactionTypeConvention(
        transaction_type=tx,
        is_exchange_listed=listed,
        is_derivative=deriv,
        is_physical=phys if is_physical is None else is_physical,
        is_multi_leg=multi,
        default_settlement_convention_id=default_settlement_convention_id,
        default_contract_convention_id=default_contract_convention_id,
        notes=notes,
    )
