"""Named binary64 arrays. NaN marks missing inputs, infinities are invalid."""
from dataclasses import dataclass

from .dimensions import Axis
from .masks import Issue, mask_for
from .validation import validate_shape


@dataclass(frozen=True, slots=True, eq=False, init=False)
class PayoffArray:
    values: object
    axes: tuple[Axis, ...]
    flags: object

    def __init__(self, values, axes, *, missing_mask=None):
        import numpy as np
        raw = np.asarray(values)
        if raw.dtype.kind not in "biuf":
            raise TypeError("Explicitly convert real analytical inputs to numeric arrays")
        axes = validate_shape(raw.shape, axes)
        data = np.array(raw, dtype=np.float64, copy=True)
        flags = np.asarray(np.isnan(data), dtype=np.uint8)
        if np.ma.isMaskedArray(values):
            flags |= np.ma.getmaskarray(values).astype(np.uint8)
        if missing_mask is not None:
            flags |= mask_for(missing_mask, data.shape).astype(np.uint8)
        flags[np.isinf(data) & (flags == 0)] = Issue.NONFINITE
        self._set(data, axes, flags)

    def _set(self, values, axes, flags):
        import numpy as np
        if flags.any():
            np.copyto(values, np.nan, where=flags != 0)
        values.setflags(write=False)
        flags.setflags(write=False)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "axes", axes)
        object.__setattr__(self, "flags", flags)

    @classmethod
    def _result(cls, values, axes, flags):
        import numpy as np
        values = np.array(values, dtype=np.float64, copy=True)
        axes = validate_shape(values.shape, axes)
        flags = np.array(flags, dtype=np.uint8, copy=True)
        if flags.shape != values.shape:
            raise ValueError("Result flags must match the output shape")
        flags[(flags == 0) & ~np.isfinite(values)] = Issue.OVERFLOW
        obj = object.__new__(cls)
        obj._set(values, axes, flags)
        return obj

    @property
    def shape(self):
        return self.values.shape

    @property
    def missing_mask(self):
        return (self.flags & int(Issue.MISSING)) != 0

    @property
    def invalid_mask(self):
        return self.flags != 0

    def __array__(self, dtype=None, copy=None):
        if copy is False and dtype is not None and self.values.dtype != dtype:
            raise ValueError("Cannot change dtype without a copy")
        return self.values.astype(dtype or self.values.dtype, copy=bool(copy))

    def diagnostics(self, *, offset=0, limit=16):
        """Report affected scenario counts and a bounded sample of their global indices."""
        import numpy as np
        flags = self.flags
        if Axis.SCENARIO in self.axes:
            others = tuple(i for i, axis in enumerate(self.axes) if axis != Axis.SCENARIO)
            flags = np.bitwise_or.reduce(flags, axis=others)
        result = {}
        for issue in Issue:
            matches = flags & int(issue)
            count = int(np.count_nonzero(matches))
            if count:
                sample = tuple(int(i) + offset for i in np.flatnonzero(matches)[:limit])
                result[issue.name.lower()] = (count, sample)
        return result

    def select(self, axis, index):
        position = self.axes.index(Axis(axis))
        key = [slice(None)] * len(self.axes)
        key[position] = index
        axes = self.axes if isinstance(index, slice) else self.axes[:position] + self.axes[position+1:]
        return self._result(self.values[tuple(key)], axes, self.flags[tuple(key)])


def as_array(value, axes=(Axis.SCENARIO,)):
    """Unlabelled data is accepted only in the primary argument's documented layout."""
    return value if isinstance(value, PayoffArray) else PayoffArray(value, axes)
