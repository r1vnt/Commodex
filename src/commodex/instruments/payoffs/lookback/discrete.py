"""Discrete (regular or irregular schedule) lookback extrema evaluation (Section 12)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from .historical_extrema import (
    ExternalExtremaAttestation,
    LookbackRevisionPolicy,
    RealisedExtrema,
    coerce_lookback_observations,
    compute_realised_extrema,
)

__all__ = ("evaluate_discrete_lookback_extrema",)


def _extract_raw_and_meta(context: Any, path_key: str) -> tuple[Any, bool, tuple[str, ...]]:
    if context is None:
        return None, False, ()
    raw = None
    mon_complete = True
    fut_reqs: tuple[str, ...] = ()

    if isinstance(context, Mapping):
        raw = context.get(path_key)
        flag = context.get(f"{path_key}__complete", context.get("monitoring_complete"))
        if isinstance(flag, bool):
            mon_complete = flag
        fr = context.get(f"{path_key}__future_requirements", context.get("future_requirements", ()))
        if isinstance(fr, (tuple, list)):
            fut_reqs = tuple(str(x) for x in fr)
    else:
        if hasattr(context, "get_observation_value"):
            v, ok, _ = context.get_observation_value(path_key)
            if ok:
                raw = v
        meta = getattr(context, "metadata", None)
        if isinstance(meta, Mapping):
            flag = meta.get(f"{path_key}__complete", meta.get("monitoring_complete"))
            if isinstance(flag, bool):
                mon_complete = flag
            fr = meta.get(f"{path_key}__future_requirements", meta.get("future_requirements", ()))
            if isinstance(fr, (tuple, list)):
                fut_reqs = tuple(str(x) for x in fr)
    return raw, mon_complete, fut_reqs


def evaluate_discrete_lookback_extrema(
    *,
    context: Any,
    path_key: str,
    revision_policy: LookbackRevisionPolicy = LookbackRevisionPolicy.LATEST_AVAILABLE,
    window_start: date | datetime | None = None,
    window_end: date | datetime | None = None,
    expected_count: int | None = None,
    require_all_final: bool = False,
) -> RealisedExtrema:
    """Evaluate discrete/irregular lookback extrema from ``context`` preserving partial-window state."""
    raw, mon_complete, fut_reqs = _extract_raw_and_meta(context, path_key)
    if isinstance(raw, ExternalExtremaAttestation):
        return RealisedExtrema(
            known_maximum=raw.maximum,
            known_minimum=raw.minimum,
            is_complete=raw.is_complete,
            all_final=raw.is_complete,
            revision_policy=revision_policy,
            detail=f"external_attestation:{raw.attestation_id}",
        )

    obs = coerce_lookback_observations(raw, path_key)
    if obs is None:
        return RealisedExtrema(
            known_maximum=None,
            known_minimum=None,
            expected_count=expected_count,
            future_requirements=fut_reqs or (path_key,),
            is_complete=False,
            all_final=False,
            revision_policy=revision_policy,
            detail=f"missing_observations:{path_key}",
        )

    return compute_realised_extrema(
        obs,
        revision_policy=revision_policy,
        window_start=window_start,
        window_end=window_end,
        expected_count=expected_count,
        future_requirements=fut_reqs,
        monitoring_complete=mon_complete,
        require_all_final=require_all_final,
    )
