"""Shared provider boundary. Selection and conversion belong to the resolver."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import replace

from ...specifications.identifiers import _text
from ..resolution import _contract, _ids, resolve_observation
from ..types import (
    BaseObservationRequirement, ObservationBatch, ObservationContext,
    ObservationRequirement as DatedRequirement, ObservationResult,
)
from .validation import AdapterError


def _dated(requirement):
    if isinstance(requirement, DatedRequirement):
        return requirement
    req = _contract(requirement)
    if len(req.effective_keys) != 1:
        raise AdapterError("A provider request must identify one observation key")
    return DatedRequirement(
        requirement=BaseObservationRequirement(
            requirement_id=req.requirement_id, observation_type=req.observable_reference.observation_type,
            observable_reference=req.observable_reference, required_unit=req.required_unit,
            required_currency=req.required_currency, required=req.required,
            missing_data_policy=req.missing_data_policy.value,
        ),
        observation_key=req.effective_keys[0],
    )


def _local_request(requirement, context, provider_id):
    """Remove only the transport ID already handled by this adapter."""
    req = _contract(requirement)
    ref = req.observable_reference
    if context.provider_id == provider_id:
        context = replace(context, provider_id=None)
    if ref.provider_id == provider_id:
        req = replace(req, observable_reference=replace(ref, provider_id=None))
    # A permitted adapter may supply records with no provider field of their own.
    allowed = req.metadata.get("allowed_provider_ids")
    if allowed is not None and provider_id in _ids(allowed):
        req = replace(req, metadata={k: v for k, v in req.metadata.items() if k != "allowed_provider_ids"})
    return req, context


def _check_route(requirement, context, provider_id):
    """Reject an unauthorised lookup before calling any external callback."""
    req = _contract(requirement)
    for pin in (context.provider_id, req.observable_reference.provider_id):
        if pin is not None and pin != provider_id:
            raise AdapterError(f"Provider {provider_id!r} conflicts with requested provider {pin!r}")
    allowed = req.metadata.get("allowed_provider_ids")
    if allowed is not None and provider_id not in _ids(allowed):
        raise AdapterError(f"Provider {provider_id!r} is not authorised")


def _resolve(requirement, context, provider_id, **inputs):
    dated = _dated(requirement)
    req, local = _local_request(requirement, context, provider_id)
    result = resolve_observation(req, context=local, **inputs)
    diagnostics = result.diagnostics + tuple(r.reason for r in result.rejected_candidates)
    return ObservationResult(requirement=dated, observation=result.observation, diagnostics=diagnostics)


class BaseObservationAdapter(ABC):
    def __init__(self, provider_id: str):
        self._provider_id = _text(provider_id, "provider_id")

    @property
    def provider_id(self) -> str:
        return self._provider_id

    @abstractmethod
    def get_observation(self, requirement, *, context: ObservationContext) -> ObservationResult:
        """Return one typed result, including unresolved requests."""

    def get_observations_bulk(self, requirements, *, context: ObservationContext) -> ObservationBatch:
        requests = tuple(requirements)
        results = tuple(self.get_observation(req, context=context) for req in requests)
        return ObservationBatch(requirements=tuple(_dated(req) for req in requests),
                                results=results, context=context)
