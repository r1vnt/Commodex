"""Deterministic pure-function evaluation cache keyed by payoff, context, and options fingerprints (Section 34)."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ...specifications.identifiers import _text
from .types import EvaluationOutcome

__all__ = (
    "EvaluationCacheKey",
    "EvaluationCache",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EvaluationCacheKey:
    """Immutable composite key ensuring cache isolation across payoffs, contexts, modes, and options."""

    payoff_fingerprint: str
    context_fingerprint: str
    backend: str
    options_fingerprint: str = "default"

    def __post_init__(self) -> None:
        object.__setattr__(self, "payoff_fingerprint", _text(self.payoff_fingerprint, "payoff_fingerprint"))
        object.__setattr__(self, "context_fingerprint", _text(self.context_fingerprint, "context_fingerprint"))
        object.__setattr__(self, "backend", _text(self.backend, "backend"))
        object.__setattr__(self, "options_fingerprint", _text(self.options_fingerprint, "options_fingerprint"))


class EvaluationCache:
    """Bounded deterministic in-memory evaluation cache (opt-in via ``EvaluationOptions.enable_caching``)."""

    def __init__(self, max_entries: int = 1024) -> None:
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1:
            raise ValueError("max_entries must be a positive int")
        self._max_entries = max_entries
        self._store: dict[EvaluationCacheKey, EvaluationOutcome] = {}
        self._hits = 0
        self._misses = 0

    @property
    def hits(self) -> int:
        return self._hits

    @property
    def misses(self) -> int:
        return self._misses

    def __len__(self) -> int:
        return len(self._store)

    def get(self, key: EvaluationCacheKey) -> EvaluationOutcome | None:
        hit = self._store.get(key)
        if hit is not None:
            self._hits += 1
            return replace(hit, from_cache=True)
        self._misses += 1
        return None

    def put(self, key: EvaluationCacheKey, outcome: EvaluationOutcome) -> None:
        if len(self._store) >= self._max_entries and key not in self._store:
            oldest = next(iter(self._store))
            del self._store[oldest]
        self._store[key] = replace(outcome, from_cache=False)

    def clear(self) -> None:
        self._store.clear()
        self._hits = 0
        self._misses = 0
