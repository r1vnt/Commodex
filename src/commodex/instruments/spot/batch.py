"""Ordered, bounded spot resolution with immutable, per-request inputs."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ..base.support.batch import ordered_map
from .context import SpotContext
from .exceptions import SpotResolutionError
from .resolution import SpotResolutionEngine
from .results import ResolvedSpotInstrument


@dataclass(frozen=True, slots=True)
class SpotRequest:
    source: object
    inputs: Mapping[str, object] = field(default_factory=dict)
    context: SpotContext | None = None

    def __post_init__(self):
        object.__setattr__(self, "inputs", MappingProxyType(dict(self.inputs)))


@dataclass(frozen=True, slots=True)
class SpotBatchItem:
    index: int
    result: ResolvedSpotInstrument | None = None
    error: SpotResolutionError | None = None


def iter_resolve_spots(sources: Iterable, context: SpotContext, *, resolver=None, workers=1,
                       chunk_size=256, fail_fast=False):
    """Yield in input order. Only opt into workers for thread-safe providers."""
    engine = SpotResolutionEngine() if resolver is None else resolver

    def evaluate(index, item):
        request = item if isinstance(item, SpotRequest) else SpotRequest(item)
        try:
            result = engine.resolve(request.source, request.context or context, **request.inputs)
            if not isinstance(result, ResolvedSpotInstrument):
                raise TypeError("Expected a resolved spot instrument")
            if fail_fast and result.status == "invalid":
                raise SpotResolutionError(f"Invalid spot at index {index}")
            return SpotBatchItem(index, result=result)
        except Exception as exc:
            if fail_fast:
                raise
            error = SpotResolutionError(f"Resolution failed at index {index} ({type(exc).__name__})")
            error.__cause__ = exc
            return SpotBatchItem(index, error=error)

    yield from ordered_map(evaluate, sources, workers=workers, chunk_size=chunk_size)


def resolve_spots(sources, context, **options) -> tuple[SpotBatchItem, ...]:
    return tuple(iter_resolve_spots(sources, context, **options))
