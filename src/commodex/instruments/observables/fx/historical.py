"""Historical FX fixing resolution preventing silent live-FX substitution (Section 13.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from .currency_pair import CurrencyPair, parse_currency_pair
from .inverse import invert_fx_observation
from .types import FXObservation, FXOriginKind, FXRateType

__all__ = (
    "resolve_historical_fx_fixing",
    "ensure_historical_fx_fixing",
)


def resolve_historical_fx_fixing(
    observations: Sequence[FXObservation],
    *,
    pair: CurrencyPair | str,
    required_date: date,
    fixing_methodology: str | None = None,
    allow_inverse: bool = True,
) -> FXObservation:
    """Resolve an official historical FX fixing for ``required_date`` — never substitutes live/current FX."""
    if type(required_date) is not date:
        raise TypeError("required_date must be an exact civil date")
    target = parse_currency_pair(pair)
    obs_list = tuple(observations)
    if any(not isinstance(o, FXObservation) for o in obs_list):
        raise TypeError("observations must contain FXObservation instances")

    direct: list[FXObservation] = []
    inverted: list[FXObservation] = []

    for obs in obs_list:
        if obs.origin_kind is not FXOriginKind.OFFICIAL_FIXING and obs.rate_type is not FXRateType.FIXING:
            continue
        if obs.reference_date != required_date:
            continue
        if fixing_methodology is not None and obs.fixing_methodology != fixing_methodology:
            continue
        if obs.pair == target:
            direct.append(obs)
        elif allow_inverse and obs.pair == target.inverted():
            inverted.append(obs)

    if direct:
        direct.sort(key=lambda o: (o.revision, o.reference_timestamp))
        return direct[-1]
    if inverted:
        inverted.sort(key=lambda o: (o.revision, o.reference_timestamp))
        return invert_fx_observation(inverted[-1])

    raise ValueError(
        f"No official historical FX fixing found for {target} on {required_date}"
        + (f" (methodology={fixing_methodology!r})" if fixing_methodology else "")
        + "; refusing to substitute current or live spot FX"
    )


def ensure_historical_fx_fixing(
    observation: FXObservation,
    *,
    required_date: date,
    fixing_methodology: str | None = None,
) -> FXObservation:
    """Verify that ``observation`` is an official fixing matching ``required_date`` (never current live FX)."""
    if not isinstance(observation, FXObservation):
        raise TypeError("observation must be an FXObservation")
    if type(required_date) is not date:
        raise TypeError("required_date must be an exact civil date")
    if observation.origin_kind is not FXOriginKind.OFFICIAL_FIXING and observation.rate_type is not FXRateType.FIXING:
        raise ValueError(
            f"FX observation for {observation.pair} (origin_kind={observation.origin_kind.value!r}) "
            "is not an official historical fixing and cannot substitute for one"
        )
    if observation.reference_date != required_date:
        raise ValueError(
            f"FX fixing reference_date ({observation.reference_date}) does not match required historical date "
            f"({required_date}); refusing cross-date FX substitution"
        )
    if fixing_methodology is not None and observation.fixing_methodology != fixing_methodology:
        raise ValueError(
            f"FX fixing methodology ({observation.fixing_methodology!r}) != required ({fixing_methodology!r})"
        )
    return observation
