"""Continuous lookback extrema requiring continuous coverage attestation or external official high/low (Section 12)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from .discrete import evaluate_discrete_lookback_extrema
from .historical_extrema import (
    ExternalExtremaAttestation,
    LookbackRevisionPolicy,
    RealisedExtrema,
)

__all__ = ("evaluate_continuous_lookback_extrema",)


def _is_continuous_coverage_confirmed(context: Any, path_key: str) -> bool:
    if context is None:
        return False
    if isinstance(context, Mapping):
        return bool(
            context.get(f"{path_key}__continuous_coverage_confirmed", context.get("continuous_coverage_confirmed", False))
        )
    meta = getattr(context, "metadata", None)
    if isinstance(meta, Mapping):
        return bool(
            meta.get(f"{path_key}__continuous_coverage_confirmed", meta.get("continuous_coverage_confirmed", False))
        )
    return False


def evaluate_continuous_lookback_extrema(
    *,
    context: Any,
    path_key: str,
    external_attestation_key: str | None = None,
    revision_policy: LookbackRevisionPolicy = LookbackRevisionPolicy.LATEST_AVAILABLE,
    window_start: date | datetime | None = None,
    window_end: date | datetime | None = None,
    require_all_final: bool = False,
) -> RealisedExtrema:
    """Evaluate continuously monitored lookback extrema without simulating unobserved extrema from sparse points."""
    ext: Any = None
    if isinstance(context, Mapping):
        if external_attestation_key and external_attestation_key in context:
            ext = context[external_attestation_key]
        elif "external_extrema_attestation" in context:
            ext = context["external_extrema_attestation"]
    elif external_attestation_key and context is not None and hasattr(context, "get_observation_value"):
        v, ok, _ = context.get_observation_value(external_attestation_key)
        if ok:
            ext = v

    if isinstance(ext, ExternalExtremaAttestation):
        return RealisedExtrema(
            known_maximum=ext.maximum,
            known_minimum=ext.minimum,
            is_complete=ext.is_complete,
            all_final=ext.is_complete,
            revision_policy=revision_policy,
            detail=f"continuous_external_attestation:{ext.attestation_id}",
        )

    disc = evaluate_discrete_lookback_extrema(
        context=context,
        path_key=path_key,
        revision_policy=revision_policy,
        window_start=window_start,
        window_end=window_end,
        require_all_final=require_all_final,
    )

    # Sparse discrete points alone cannot establish continuous extrema unless coverage is explicitly attested
    if not _is_continuous_coverage_confirmed(context, path_key):
        return RealisedExtrema(
            known_maximum=disc.known_maximum,
            known_minimum=disc.known_minimum,
            max_observation_id=disc.max_observation_id,
            min_observation_id=disc.min_observation_id,
            observation_count=disc.observation_count,
            expected_count=disc.expected_count,
            future_requirements=(*disc.future_requirements, f"{path_key}:continuous_coverage_unconfirmed"),
            is_complete=False,
            all_final=disc.all_final,
            revision_policy=revision_policy,
            superseded_ids=disc.superseded_ids,
            detail="insufficient_continuous_coverage_sparse_observations",
        )

    return disc
