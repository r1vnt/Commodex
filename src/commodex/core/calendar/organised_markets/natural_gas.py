"""Gas nominations and trading gates use explicit market-area/product rules."""

from ..exchanges.gate_closures import GateClosureRule, get_gate_closure_schedule

__all__ = ("GateClosureRule", "get_gate_closure_schedule")
