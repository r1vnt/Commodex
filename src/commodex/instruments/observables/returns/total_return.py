"""Total-return calculations combining base/excess return with explicit collateral or carry components (Section 15.1)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from .types import ReturnObservation, ReturnType

__all__ = ("compute_total_return",)

_ONE = Decimal("1")


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"{name} must be finite")
    return d


def compute_total_return(
    observable_id: str,
    *,
    start_date: date,
    end_date: date,
    excess_return: Decimal | int | str,
    collateral_return: Decimal | int | str = Decimal("0"),
    additional_components: Mapping[str, Decimal | int | str] | None = None,
    compounded: bool = True,
    currency: str | None = None,
) -> ReturnObservation:
    """Compute total return combining ``excess_return``, ``collateral_return``, and optional named components.

    - ``compounded=True`` (default): ``(1 + r_excess) * (1 + r_collateral) * prod(1 + r_k) - 1``
    - ``compounded=False``: ``r_excess + r_collateral + sum(r_k)``
    """
    r_ex = _dec(excess_return, "excess_return")
    r_col = _dec(collateral_return, "collateral_return")
    extras = {k: _dec(v, f"additional_components[{k}]") for k, v in (additional_components or {}).items()}

    if compounded:
        factor = (_ONE + r_ex) * (_ONE + r_col)
        for v in extras.values():
            factor *= _ONE + v
        total = factor - _ONE
    else:
        total = r_ex + r_col + sum(extras.values(), Decimal("0"))

    return ReturnObservation(
        observable_id=observable_id,
        return_type=ReturnType.TOTAL_RETURN,
        start_date=start_date,
        end_date=end_date,
        value=total,
        currency=currency,
        metadata={
            "compounded": compounded,
            "excess_return": str(r_ex),
            "collateral_return": str(r_col),
            "additional_components": {k: str(v) for k, v in sorted(extras.items())},
        },
    )
