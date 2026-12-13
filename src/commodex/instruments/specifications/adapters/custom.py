"""Extensible custom specification provider socket for proprietary databases and APIs."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from threading import RLock
from typing import Any

from ..base import ProductSpecification
from ..types import SpecificationContext
from .base import (
    AdapterError,
    BaseSpecificationAdapter,
    InstrumentSpecification,
    ProviderCategory,
    SpecificationNotFoundError,
    parse_specification_record,
)

__all__ = ["CustomSpecificationAdapter"]

ListCallback = Callable[[], Iterable[ProductSpecification | Mapping[str, Any]]]
GetCallback = Callable[[str, SpecificationContext | None], ProductSpecification | Mapping[str, Any] | None]


class CustomSpecificationAdapter(BaseSpecificationAdapter):
    """Extensible provider socket for exchanges, clearing houses, PRAs, desks, and proprietary DBs."""

    def __init__(
        self,
        provider_id: str,
        *,
        category: ProviderCategory | str = ProviderCategory.INTERNAL_TRADING_SYSTEM,
        list_fn: ListCallback | None = None,
        get_product_fn: GetCallback | None = None,
        get_instrument_fn: GetCallback | None = None,
        cache_catalogue: bool = False,
    ) -> None:
        super().__init__(provider_id, category=category)
        for name, fn in (
            ("list_fn", list_fn),
            ("get_product_fn", get_product_fn),
            ("get_instrument_fn", get_instrument_fn),
        ):
            if fn is not None and not callable(fn):
                raise TypeError(f"{name} must be callable")
        if type(cache_catalogue) is not bool:
            raise TypeError("cache_catalogue must be bool")
        self._list_fn = list_fn
        self._get_product_fn = get_product_fn
        self._get_instrument_fn = get_instrument_fn
        self._cache_catalogue = cache_catalogue
        self._lock = RLock()
        self._cached: tuple[ProductSpecification, ...] | None = None

    def clear_cache(self) -> None:
        with self._lock:
            self._cached = None

    def fetch_all(self) -> Iterable[ProductSpecification | Mapping[str, Any]]:
        if self._list_fn is not None:
            return self._list_fn()
        return ()

    def list_specifications(self) -> tuple[ProductSpecification, ...]:
        with self._lock:
            if self._cache_catalogue and self._cached is not None:
                return self._cached
            try:
                raw = self.fetch_all()
                specs = tuple(
                    sorted(
                        (parse_specification_record(item, provider_id=self.provider_id) for item in raw),
                        key=lambda s: (str(s.specification_id), str(s.version)),
                    )
                )
            except AdapterError:
                raise
            except Exception as exc:
                raise AdapterError(f"Custom provider {self.provider_id!r} failed: {exc}") from exc
            if self._cache_catalogue:
                self._cached = specs
            return specs

    def get_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> ProductSpecification:
        if self._get_product_fn is not None:
            found = self._get_product_fn(product_id, context)
            if found is None:
                raise SpecificationNotFoundError(f"Product {product_id!r} not found in {self.provider_id!r}")
            return parse_specification_record(found, provider_id=self.provider_id)
        return super().get_product(product_id, context=context)

    def get_instrument(
        self,
        instrument_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> InstrumentSpecification:
        if self._get_instrument_fn is not None:
            found = self._get_instrument_fn(instrument_id, context)
            if found is None:
                raise SpecificationNotFoundError(f"Instrument {instrument_id!r} not found in {self.provider_id!r}")
            return parse_specification_record(found, provider_id=self.provider_id)
        return super().get_instrument(instrument_id, context=context)
