"""Core generation protocols consumed by instruments and custom source handlers."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ...base.protocols import InstrumentProtocol
from ..base import CashFlow
from .context import CashFlowContext
from .enums import CashFlowGenerationSource
from .result import CashFlowGenerationResult

__all__ = (
    "CashFlowGenerator",
    "SourceCashFlowHandler",
)


@runtime_checkable
class CashFlowGenerator(Protocol):
    """Core protocol implemented by cashflow generation engines and instrument-specific generators."""

    def generate(
        self,
        instrument: InstrumentProtocol,
        context: CashFlowContext,
    ) -> CashFlowGenerationResult:
        ...


@runtime_checkable
class SourceCashFlowHandler(Protocol):
    """Extensible plugin handler producing candidate cashflows for a custom generation source."""

    @property
    def source(self) -> CashFlowGenerationSource:
        ...

    def produce(
        self,
        instrument: InstrumentProtocol,
        context: CashFlowContext,
    ) -> tuple[CashFlow, ...]:
        ...
