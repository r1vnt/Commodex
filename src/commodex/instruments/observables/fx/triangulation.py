"""FX triangulation through an explicit or discovered pivot currency (Section 13.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

from .cross import derive_cross_rate
from .currency_pair import CurrencyPair, parse_currency_pair
from .inverse import invert_fx_observation
from .types import FXObservation

__all__ = ("triangulate_fx_rate",)


def triangulate_fx_rate(
    observations: Sequence[FXObservation],
    *,
    target_pair: CurrencyPair | str,
    pivot_currency: str | None = None,
    max_timing_mismatch: timedelta | None = None,
    require_same_tenor: bool = True,
    require_same_value_date: bool = True,
) -> FXObservation:
    """Resolve ``target_pair`` directly, via inversion, or via pivot triangulation from ``observations``.

    Never assumes a rate of 1 between distinct currencies and enforces compatible timestamps,
    tenors, and value dates across triangulated legs.
    """
    target = parse_currency_pair(target_pair)
    obs_list = tuple(observations)
    if any(not isinstance(o, FXObservation) for o in obs_list):
        raise TypeError("observations must contain FXObservation instances")

    # 1. Direct match (if no explicit pivot forced)
    if pivot_currency is None:
        for obs in obs_list:
            if obs.pair == target:
                return obs
        for obs in obs_list:
            if obs.pair == target.inverted():
                return invert_fx_observation(obs)

    # 2. Pivot triangulation across two legs sharing a pivot currency
    explicit_pivot = pivot_currency.strip().upper() if pivot_currency is not None else None
    if explicit_pivot is not None and explicit_pivot in {target.base, target.quote}:
        raise ValueError(
            f"Pivot currency {explicit_pivot!r} must differ from both {target.base} and {target.quote}"
        )

    candidates: list[tuple[FXObservation, FXObservation, str]] = []
    for i, leg1 in enumerate(obs_list):
        for leg2 in obs_list[i + 1 :]:
            c1 = {leg1.base_currency, leg1.quote_currency}
            c2 = {leg2.base_currency, leg2.quote_currency}
            shared = c1 & c2
            if len(shared) != 1:
                continue
            piv = next(iter(shared))
            if explicit_pivot is not None and piv != explicit_pivot:
                continue
            if {target.base, target.quote}.issubset(c1 | c2) and piv not in {target.base, target.quote}:
                candidates.append((leg1, leg2, piv))

    if not candidates:
        pivot_msg = f" via pivot {explicit_pivot}" if explicit_pivot else ""
        raise ValueError(
            f"No compatible FX observations available to triangulate {target}{pivot_msg}; "
            "refusing to assume a rate of 1 between distinct currencies"
        )

    # Deterministic selection: prefer smallest timing mismatch, then USD/EUR pivot convention
    def _rank(item: tuple[FXObservation, FXObservation, str]) -> tuple[timedelta, int, str]:
        l1, l2, piv = item
        mismatch = abs(l1.reference_timestamp - l2.reference_timestamp)
        piv_pref = 0 if piv == "USD" else (1 if piv == "EUR" else 2)
        return (mismatch, piv_pref, piv)

    candidates.sort(key=_rank)
    leg1, leg2, _ = candidates[0]
    return derive_cross_rate(
        leg1,
        leg2,
        target_pair=target,
        max_timing_mismatch=max_timing_mismatch,
        require_same_tenor=require_same_tenor,
        require_same_value_date=require_same_value_date,
    )
