"""Composite convention provider combining multiple underlying providers."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from ..enums import ConventionFamily
from ..protocols import ConventionProvider
from ..types import ConventionSpec
from .base import AdapterError, BaseConventionProvider

__all__ = [
    "CompositeConflictPolicy",
    "CompositeConventionProvider",
]


class CompositeConflictPolicy(StrEnum):
    """Conflict resolution strategy when multiple providers define the same ``(id, version)``."""

    FIRST_WINS = "first_wins"
    LAST_WINS = "last_wins"
    RAISE = "raise"


class CompositeConventionProvider(BaseConventionProvider):
    """Combines multiple ordered :class:`ConventionProvider` instances into one catalogue."""

    def __init__(
        self,
        providers: Iterable[ConventionProvider],
        *,
        provider_id: str = "composite",
        conflict_policy: CompositeConflictPolicy = CompositeConflictPolicy.FIRST_WINS,
    ) -> None:
        super().__init__(provider_id)
        child_list = tuple(providers)
        if not child_list:
            raise ValueError("CompositeConventionProvider requires at least one child provider")
        for child in child_list:
            if not isinstance(child, ConventionProvider):
                raise TypeError(
                    f"Expected ConventionProvider, got {type(child).__name__}"
                )
        self._providers = child_list
        self._conflict_policy = CompositeConflictPolicy(conflict_policy)

    @property
    def providers(self) -> tuple[ConventionProvider, ...]:
        return self._providers

    @property
    def conflict_policy(self) -> CompositeConflictPolicy:
        return self._conflict_policy

    def list_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> tuple[ConventionSpec, ...]:
        target_family = ConventionFamily(family) if family is not None else None
        merged: dict[tuple[str, str], ConventionSpec] = {}
        owners: dict[tuple[str, str], str] = {}

        for child in self._providers:
            child_specs = child.list_conventions(family=target_family)
            for spec in child_specs:
                key = (str(spec.convention_id), str(spec.version))
                if key in merged:
                    if self._conflict_policy is CompositeConflictPolicy.RAISE:
                        raise AdapterError(
                            f"Conflict on {spec.reference} between providers "
                            f"{owners[key]!r} and {child.provider_id!r}"
                        )
                    if self._conflict_policy is CompositeConflictPolicy.FIRST_WINS:
                        continue
                merged[key] = spec
                owners[key] = child.provider_id

        return tuple(merged[k] for k in sorted(merged))
