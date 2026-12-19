"""Normalise external field names or records before contractual checks."""

from dataclasses import replace

from ..types import ObservationResult
from .base import _check_route
from .mapping import parse_observation_record
from .provider_adapter import ProviderAdapter, adapt_response


class NormalisingObservationAdapter(ProviderAdapter):
    def __init__(self, provider, *, columns=None, normalise=None):
        super().__init__(provider)
        self._columns = dict(columns or {})
        if normalise is not None and not callable(normalise):
            raise TypeError("Expected a normalisation callback")
        self._normalise = normalise

    def get_observation(self, requirement, *, context):
        _check_route(requirement, context, self.provider_id)
        raw = self.provider.get_observation(requirement, context=context)
        diagnostics = ()
        if isinstance(raw, ObservationResult):
            diagnostics = raw.diagnostics
            raw = raw.observation
        if raw is not None:
            if self._normalise is not None:
                raw = self._normalise(raw)
            raw = parse_observation_record(raw, columns=self._columns)
        result = adapt_response(raw, requirement, context, self.provider_id)
        return replace(result, diagnostics=diagnostics + result.diagnostics)
