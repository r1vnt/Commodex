"""Concrete compound option classes: CallOnCall, CallOnPut, PutOnCall, PutOnPut (Section 16.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import CompoundOptionKind, CompoundOptionPayoff

__all__ = (
    "CallOnCallPayoff",
    "CallOnPutPayoff",
    "PutOnCallPayoff",
    "PutOnPutPayoff",
)


@dataclass(frozen=True, kw_only=True)
class CallOnCallPayoff(CompoundOptionPayoff):
    """Right to purchase an underlying call option for ``compound_strike``."""

    compound_kind: CompoundOptionKind = CompoundOptionKind.CALL_ON_CALL

    def __post_init__(self) -> None:
        if self.compound_kind is not CompoundOptionKind.CALL_ON_CALL:
            raise ValueError("CallOnCallPayoff requires compound_kind=CALL_ON_CALL")
        super().__post_init__()


@dataclass(frozen=True, kw_only=True)
class CallOnPutPayoff(CompoundOptionPayoff):
    """Right to purchase an underlying put option for ``compound_strike``."""

    compound_kind: CompoundOptionKind = CompoundOptionKind.CALL_ON_PUT

    def __post_init__(self) -> None:
        if self.compound_kind is not CompoundOptionKind.CALL_ON_PUT:
            raise ValueError("CallOnPutPayoff requires compound_kind=CALL_ON_PUT")
        super().__post_init__()


@dataclass(frozen=True, kw_only=True)
class PutOnCallPayoff(CompoundOptionPayoff):
    """Right to sell an underlying call option for ``compound_strike``."""

    compound_kind: CompoundOptionKind = CompoundOptionKind.PUT_ON_CALL

    def __post_init__(self) -> None:
        if self.compound_kind is not CompoundOptionKind.PUT_ON_CALL:
            raise ValueError("PutOnCallPayoff requires compound_kind=PUT_ON_CALL")
        super().__post_init__()


@dataclass(frozen=True, kw_only=True)
class PutOnPutPayoff(CompoundOptionPayoff):
    """Right to sell an underlying put option for ``compound_strike``."""

    compound_kind: CompoundOptionKind = CompoundOptionKind.PUT_ON_PUT

    def __post_init__(self) -> None:
        if self.compound_kind is not CompoundOptionKind.PUT_ON_PUT:
            raise ValueError("PutOnPutPayoff requires compound_kind=PUT_ON_PUT")
        super().__post_init__()
