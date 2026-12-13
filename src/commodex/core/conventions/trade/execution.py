"""Trade execution method, venue, clearing, and role conventions."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import ExecutionMethod, TradeRole

__all__ = [
    "ExecutionConvention",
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
class ExecutionConvention:
    """Contractual and operational execution method convention."""

    method: ExecutionMethod
    venue_id: str | None = None
    clearing_house_id: str | None = None
    is_cleared: bool = False
    trade_role: TradeRole = TradeRole.PRINCIPAL
    requires_confirmation: bool = True
    confirmation_channel: str | None = None
    supports_block_trades: bool = False
    supports_give_up: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        method = ExecutionMethod(self.method)
        role = TradeRole(self.trade_role)
        for flag_name in (
            "is_cleared",
            "requires_confirmation",
            "supports_block_trades",
            "supports_give_up",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "method", method)
        object.__setattr__(self, "venue_id", _opt_text(self.venue_id, "venue_id"))
        object.__setattr__(
            self, "clearing_house_id", _opt_text(self.clearing_house_id, "clearing_house_id")
        )
        object.__setattr__(self, "trade_role", role)
        object.__setattr__(
            self,
            "confirmation_channel",
            _opt_text(self.confirmation_channel, "confirmation_channel"),
        )
