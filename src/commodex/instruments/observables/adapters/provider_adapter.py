"""Bridge a third-party lookup returning a typed result, record, mapping or None."""

from dataclasses import replace

from ..types import ObservationBatch, ObservationResult
from .base import BaseObservationAdapter, _check_route, _dated, _resolve
from .mapping import parse_observation_record
from .validation import AdapterError, validate_provider


def adapt_response(raw, requirement, context, provider_id):
    diagnostics = ()
    if isinstance(raw, ObservationResult):
        diagnostics = raw.diagnostics
        raw = raw.observation
    records = () if raw is None else (parse_observation_record(raw),)
    result = _resolve(requirement, context, provider_id, observations=records)
    return replace(result, diagnostics=diagnostics + result.diagnostics)


class ProviderAdapter(BaseObservationAdapter):
    def __init__(self, provider):
        super().__init__(validate_provider(provider))
        self.provider = provider

    def get_observation(self, requirement, *, context):
        _check_route(requirement, context, self.provider_id)
        raw = self.provider.get_observation(requirement, context=context)
        return adapt_response(raw, requirement, context, self.provider_id)

    def get_observations_bulk(self, requirements, *, context):
        """Use a native batch socket when available, retaining scalar eligibility checks."""
        fetch = getattr(self.provider, "get_observations_bulk", None)
        if not callable(fetch):
            return super().get_observations_bulk(requirements, context=context)
        requests = tuple(requirements)
        for req in requests:
            _check_route(req, context, self.provider_id)
        dated = tuple(map(_dated, requests))
        batch = fetch(requests, context=context)
        if not isinstance(batch, ObservationBatch) or batch.context not in (None, context):
            raise AdapterError("Expected a batch for the requested context")
        if tuple(item.requirement for item in batch.results) != dated:
            raise AdapterError("Expected one ordered result per requested occurrence")
        results = tuple(adapt_response(raw, req, context, self.provider_id)
                        for raw, req in zip(batch.results, requests, strict=True))
        return ObservationBatch(requirements=dated, results=results, context=context)
