"""Structural extension points for settlement conventions, evaluators and catalogues.

Runtime checks verify member presence only. Type checkers verify signatures.
The concrete convention classes in this package (:class:`SettlementConvention`,
the final, hybrid, alternative and netting conventions, and so on) satisfy
:class:`VersionedSettlementConvention` without inheriting from it. Third-party
conventions only need the same two attributes to be registered or validated.

Day-count style ``settlement_date(trade_date)`` lookups are a different concern,
covered by :class:`commodex.core.conventions.protocols.SettlementConventionProtocol`.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any, Protocol, runtime_checkable

from .types import SettlementObligation, SettlementResult

__all__ = [
    "ObligationSource",
    "SettlementConventionProvider",
    "SettlementEvaluator",
    "VersionedSettlementConvention",
]


@runtime_checkable
class VersionedSettlementConvention(Protocol):
    """Any settlement convention identified by a convention id and version label."""

    @property
    def convention_id(self) -> str: ...

    @property
    def version(self) -> str: ...


@runtime_checkable
class SettlementEvaluator(Protocol):
    """Apply a convention to event inputs and return an auditable result.

    Matches the shape of ``evaluate_cash_settlement``,
    ``evaluate_physical_settlement``, ``assemble_final_settlement`` and similar
    functions: the convention comes first and everything else is keyword-only.
    """

    def __call__(self, convention: Any, /, **inputs: Any) -> SettlementResult: ...


@runtime_checkable
class ObligationSource(Protocol):
    """Anything carrying settlement obligations, such as a :class:`SettlementResult`."""

    @property
    def obligations(self) -> Iterable[SettlementObligation]: ...


@runtime_checkable
class SettlementConventionProvider(Protocol):
    """Look up settlement conventions by id, optionally pinned by version or date.

    Raise ``ValueError`` (or a subclass) when nothing, or more than one
    definition, matches.
    """

    def get(
        self,
        convention_id: str,
        version: str | None = None,
        *,
        on: date | None = None,
    ) -> VersionedSettlementConvention: ...

    def list_conventions(self) -> tuple[VersionedSettlementConvention, ...]: ...
