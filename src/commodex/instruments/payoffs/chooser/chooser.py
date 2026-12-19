"""Convenience constructors for standard call-vs-put and multi-right choosers (Section 16)."""

from __future__ import annotations

from ..base import BasePayoff
from .base import ChooserBranch, ChooserPayoff

__all__ = ("build_simple_chooser",)


def build_simple_chooser(
    *,
    payoff_id: str,
    currency: str,
    call_payoff: BasePayoff,
    put_payoff: BasePayoff,
    selection_key: str = "chooser_selection",
    allow_terminal_best_of_selection: bool = False,
) -> ChooserPayoff:
    """Create a standard Call-vs-Put :class:`ChooserPayoff`."""
    return ChooserPayoff(
        payoff_id=payoff_id,
        currency=currency,
        branches=(
            ChooserBranch(choice_id="call", payoff=call_payoff, description="Call payoff right"),
            ChooserBranch(choice_id="put", payoff=put_payoff, description="Put payoff right"),
        ),
        selection_key=selection_key,
        allow_terminal_best_of_selection=allow_terminal_best_of_selection,
    )
