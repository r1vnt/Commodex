"""Bounded caller-owned LRU cache for repeated equivalent observation queries."""

from collections import OrderedDict
from threading import RLock

from ....core.calendar.lifecycle.types import content_hash
from ..resolution import _wire
from .base import BaseObservationAdapter, _check_route
from .provider_adapter import adapt_response
from .validation import validate_provider


class CachingObservationAdapter(BaseObservationAdapter):
    """Cache successful answers until eviction or clear(). Invalidate on source changes."""

    def __init__(self, provider, *, maxsize=256):
        super().__init__(validate_provider(provider))
        if type(maxsize) is not int or maxsize <= 0:
            raise ValueError("maxsize must be a positive integer")
        self._provider = provider
        self._maxsize = maxsize
        self._cache = OrderedDict()
        self._lock = RLock()
        self._generation = 0

    def clear(self):
        with self._lock:
            self._cache.clear()
            self._generation += 1

    def get_observation(self, requirement, *, context):
        _check_route(requirement, context, self.provider_id)
        key = content_hash(_wire((type(requirement).__name__, requirement, context)))
        with self._lock:
            generation = self._generation
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        # External callbacks run without the cache lock.
        raw = self._provider.get_observation(requirement, context=context)
        # Native adapters have already applied the snapshot and contractual policy.
        result = raw if isinstance(self._provider, BaseObservationAdapter) else adapt_response(
            raw, requirement, context, self.provider_id
        )
        with self._lock:
            if generation == self._generation and result.observation is not None:
                self._cache[key] = result
                self._cache.move_to_end(key)
                if len(self._cache) > self._maxsize:
                    self._cache.popitem(last=False)
        return result
