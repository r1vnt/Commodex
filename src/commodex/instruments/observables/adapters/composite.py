"""Explicit routing across providers, preserving child observation provenance."""

from dataclasses import replace

from ..resolution import _ids
from ..types import ObservationResult
from .base import BaseObservationAdapter, _dated, _local_request
from .provider_adapter import adapt_response
from .validation import AdapterError, validate_provider


class CompositeObservationAdapter(BaseObservationAdapter):
    """Route by ID. Only an explicit fallback chain allows another source to be queried."""

    def __init__(self, providers, *, provider_id="composite", primary=None, fallback_ids=()):
        super().__init__(provider_id)
        self._providers = {}
        for provider in providers:
            pid = validate_provider(provider)
            if pid in self._providers or pid == provider_id:
                raise AdapterError(f"Duplicate or recursive provider {pid!r}")
            self._providers[pid] = provider
        if not self._providers:
            raise AdapterError("A composite requires providers")
        self._primary = primary
        self._fallbacks = _ids(fallback_ids)
        if primary is not None and primary not in self._providers:
            raise AdapterError(f"Unknown primary {primary!r}")
        if any(pid not in self._providers for pid in self._fallbacks):
            raise AdapterError("Unknown fallback provider")

    def get_observation(self, requirement, *, context):
        req, local = _local_request(requirement, context, self.provider_id)
        declared = req.observable_reference.provider_id
        if declared and local.provider_id and declared != local.provider_id:
            raise AdapterError("Conflicting provider restrictions")
        pinned = local.provider_id or declared
        primary = pinned or self._primary
        if primary is None and len(self._providers) == 1:
            primary = next(iter(self._providers))
        if primary is None:
            raise AdapterError("Select a primary provider for this composite")
        allowed = _ids(req.metadata.get("allowed_provider_ids", tuple(self._providers)))
        fallback = () if pinned else _ids(req.metadata.get("fallback_provider_ids", self._fallbacks))
        diagnostics = []
        for pid in dict.fromkeys((primary, *fallback)):
            if pid not in allowed or pid not in self._providers:
                diagnostics.append(f"Provider {pid!r} unavailable or unauthorised")
                continue
            child_context = replace(local, provider_id=pid)
            try:
                raw = self._providers[pid].get_observation(req, context=child_context)
            except KeyError:
                raw = None
            result = adapt_response(raw, req, child_context, pid)
            diagnostics.extend(result.diagnostics)
            if result.observation is not None:
                diagnostics.append(f"Selected provider {pid}")
                return replace(result, requirement=_dated(requirement), diagnostics=tuple(diagnostics))
        return ObservationResult(requirement=_dated(requirement), diagnostics=tuple(diagnostics))
