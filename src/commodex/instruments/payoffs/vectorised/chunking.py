"""Scenario chunks preserve complete paths and the original scenario order."""
from dataclasses import dataclass
from ..batch.chunking import ordered_map
from ..batch.validation import positive_size
from .arrays import PayoffArray
from .backend import evaluate_vectorised
from .dimensions import Axis
from .validation import validate_shape


@dataclass(frozen=True, slots=True)
class ScenarioChunk:
    start: int
    stop: int
    result: PayoffArray

    def diagnostics(self):
        return self.result.diagnostics(offset=self.start)


def iter_vectorised(kernel, primary, *args, chunk_size=65536, workers=1, backend=None,
                    axes=None, missing_mask=None, errors="mask", **terms):
    """Slice before conversion for labelled ndarray and memory-mapped sources.

    Supply either a PayoffArray or an array with explicit axes. Keep the source
    stable during iteration. Shared kernels and backends must be thread-safe.
    """
    positive_size(chunk_size, "chunk_size")
    labelled = isinstance(primary, PayoffArray)
    if labelled:
        if axes is not None or missing_mask is not None:
            raise ValueError("The PayoffArray already defines its axes and mask")
        axes = primary.axes
    elif axes is None or not hasattr(primary, "shape"):
        raise TypeError("Supply a PayoffArray or a sliceable array with explicit axes")
    axes = validate_shape(primary.shape, axes, required=(Axis.SCENARIO,))
    position = axes.index(Axis.SCENARIO)
    size = primary.shape[position]
    if missing_mask is not None and getattr(missing_mask, "shape", None) != primary.shape:
        raise ValueError("Mask shape differs from source")

    def run(start):
        stop = min(start + chunk_size, size)

        def cut(value):
            if isinstance(value, PayoffArray) and Axis.SCENARIO in value.axes:
                if value.shape[value.axes.index(Axis.SCENARIO)] != size:
                    raise ValueError("Scenario counts differ")
                return value.select(Axis.SCENARIO, slice(start, stop))
            return value

        if labelled:
            block = cut(primary)
        else:
            key = (slice(None),) * position + (slice(start, stop),)
            mask = None if missing_mask is None else missing_mask[key]
            block = PayoffArray(primary[key], axes, missing_mask=mask)
        result = evaluate_vectorised(kernel, block, *map(cut, args),
                                     backend=backend, errors=errors,
                                     **{k: cut(v) for k, v in terms.items()})
        return ScenarioChunk(start, stop, result)

    yield from ordered_map(run, range(0, size, chunk_size), workers)
