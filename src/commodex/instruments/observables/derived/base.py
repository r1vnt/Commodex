"""Abstract base interface and callable protocol for derived observable implementations (Section 33)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from .types import DerivedInputValue, DerivedObservableKind

__all__ = (
    "BaseDerivedObservable",
    "DerivedCalculationCallable",
)


class BaseDerivedObservable(ABC):
    """Abstract base interface for deterministic derived observable calculators."""

    @property
    @abstractmethod
    def derived_id(self) -> str:
        """Canonical derived observable identifier."""

    @property
    @abstractmethod
    def kind(self) -> DerivedObservableKind:
        """Derivation archetype."""

    @property
    @abstractmethod
    def input_dependencies(self) -> tuple[str, ...]:
        """Ordered observable IDs required as inputs."""

    @abstractmethod
    def compute(
        self,
        inputs: Mapping[str, DerivedInputValue],
        parameters: Mapping[str, Any],
    ) -> Decimal:
        """Deterministically calculate exact Decimal value from resolved inputs and parameters."""


@runtime_checkable
class DerivedCalculationCallable(Protocol):
    """Protocol for registered custom derived observable calculation functions."""

    def __call__(
        self,
        inputs: Mapping[str, DerivedInputValue],
        parameters: Mapping[str, Any],
    ) -> Decimal: ...
