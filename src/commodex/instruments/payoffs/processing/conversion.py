"""Generic input-output stoichiometric conversion flow calculations (Section 22.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .base import ProcessStreamSpec

__all__ = (
    "ConversionFlows",
    "compute_conversion_flows",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversionFlows:
    """Physical input and output quantities produced for an externally supplied ``run_quantity``."""

    run_quantity: Decimal
    run_unit: str
    input_quantities: tuple[tuple[str, Decimal, str], ...]  # (stream_id, quantity, unit)
    output_quantities: tuple[tuple[str, Decimal, str], ...]  # (stream_id, quantity, unit)


def compute_conversion_flows(
    run_quantity: Decimal,
    run_unit: str,
    input_streams: Sequence[ProcessStreamSpec],
    output_streams: Sequence[ProcessStreamSpec],
    *,
    yield_multiplier: Decimal = Decimal("1"),
) -> ConversionFlows:
    """Compute physical input and output quantities from stoichiometric stream ratios."""
    rq = _exact_decimal(run_quantity, "run_quantity")
    ym = _exact_decimal(yield_multiplier, "yield_multiplier")
    if rq < Decimal("0") or ym < Decimal("0"):
        raise ValueError("run_quantity and yield_multiplier must be >= 0")

    in_q = tuple((s.stream_id, rq * s.ratio_per_run_unit, s.unit) for s in input_streams)
    out_q = tuple((s.stream_id, rq * s.ratio_per_run_unit * ym, s.unit) for s in output_streams)
    return ConversionFlows(
        run_quantity=rq,
        run_unit=run_unit,
        input_quantities=in_q,
        output_quantities=out_q,
    )
