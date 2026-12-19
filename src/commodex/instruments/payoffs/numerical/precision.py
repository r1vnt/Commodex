"""Explicit Decimal precision context managers without mutating global thread defaults (Section 35.3)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Context, Decimal, localcontext

from ....core.conventions.enums import RoundingMode

__all__ = (
    "decimal_context",
    "quantize_decimal",
)


@contextmanager
def decimal_context(
    *,
    precision: int = 28,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> Iterator[Context]:
    """Thread-local Decimal arithmetic context with explicit precision and Core Conventions rounding mode."""
    if isinstance(precision, bool) or not isinstance(precision, int) or precision < 6:
        raise ValueError(f"precision must be an int >= 6 (got {precision!r})")
    mode = rounding_mode if isinstance(rounding_mode, RoundingMode) else RoundingMode(str(rounding_mode))
    with localcontext() as ctx:
        ctx.prec = precision
        ctx.rounding = mode.decimal_rounding
        yield ctx


def quantize_decimal(
    value: Decimal,
    *,
    decimals: int,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> Decimal:
    """Quantize a ``Decimal`` explicitly to ``decimals`` places under ``rounding_mode``."""
    if isinstance(decimals, bool) or not isinstance(decimals, int):
        raise TypeError("decimals must be an int")
    mode = rounding_mode if isinstance(rounding_mode, RoundingMode) else RoundingMode(str(rounding_mode))
    exp = Decimal("1").scaleb(-decimals)
    return value.quantize(exp, rounding=mode.decimal_rounding)
