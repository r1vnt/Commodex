"""Compact per-cell reasons. A True missing mask means no observation."""
from enum import IntFlag


class Issue(IntFlag):
    MISSING = 1
    NONFINITE = 2
    DOMAIN = 4
    OVERFLOW = 8


def mask_for(mask, shape):
    import numpy as np
    mask = np.asarray(mask)
    if mask.dtype.kind != "b" or mask.shape != shape:
        raise ValueError("Missing mask must be boolean and exactly match the input shape")
    return mask
