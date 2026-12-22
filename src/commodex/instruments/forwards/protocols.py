"""Structural interfaces for external forward definitions and evaluated outcomes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

from ..base.protocols import InstrumentProtocol
from .identifiers import InstrumentId
from .requirements import ForwardRequirements

if TYPE_CHECKING:
    from .base import ResolvedForward
    from .context import ForwardContext


@runtime_checkable
class ForwardInstrumentProtocol(InstrumentProtocol, Protocol):
    def get_requirements(self) -> ForwardRequirements: ...


@runtime_checkable
class ForwardProvider(Protocol):
    def get_forward(self, instrument_id: InstrumentId, *, context: ForwardContext) -> ForwardInstrumentProtocol: ...


@runtime_checkable
class ForwardResolver(Protocol):
    def resolve(self, instrument: ForwardInstrumentProtocol, context: ForwardContext) -> ResolvedForward: ...
