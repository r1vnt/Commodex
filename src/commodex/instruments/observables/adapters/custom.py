"""Adapt a user-owned callable without a provider subclass."""

from .base import BaseObservationAdapter, _check_route
from .provider_adapter import adapt_response


class CustomObservationAdapter(BaseObservationAdapter):
    def __init__(self, provider_id, get_observation):
        super().__init__(provider_id)
        if not callable(get_observation):
            raise TypeError("Expected a callable observation lookup")
        self._lookup = get_observation

    def get_observation(self, requirement, *, context):
        _check_route(requirement, context, self.provider_id)
        raw = self._lookup(requirement, context=context)
        return adapt_response(raw, requirement, context, self.provider_id)
