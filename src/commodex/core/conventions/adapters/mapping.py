"""Python mapping-backed convention provider adapter."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..enums import ConventionFamily, SourceType
from ..types import ConventionSpec
from .base import AdapterError, BaseConventionProvider, parse_convention_spec

__all__ = [
    "MappingConventionProvider",
]


class MappingConventionProvider(BaseConventionProvider):
    """Convention provider wrapping user-defined Python mappings.

    Accepts mappings whose values are:
      * :class:`ConventionSpec` instances,
      * dictionaries describing a single convention (``convention_id`` defaults to the mapping key), or
      * sequences of specs/dictionaries representing multiple versions of a convention.
    """

    def __init__(
        self,
        mapping: Mapping[str, Any],
        *,
        provider_id: str = "mapping",
        default_source_type: SourceType = SourceType.USER_DEFINED,
    ) -> None:
        super().__init__(provider_id)
        if not isinstance(mapping, Mapping):
            raise TypeError("mapping must be a Python Mapping")

        parsed: dict[tuple[str, str], ConventionSpec] = {}
        for map_key, raw_value in mapping.items():
            entries = (
                list(raw_value)
                if isinstance(raw_value, Sequence)
                and not isinstance(raw_value, (str, bytes, Mapping))
                else [raw_value]
            )
            for item in entries:
                if isinstance(item, Mapping) and "convention_id" not in item:
                    item = {"convention_id": map_key, **item}
                spec = parse_convention_spec(
                    item,
                    default_source_type=default_source_type,
                    default_source_name=self.provider_id,
                )
                key = (str(spec.convention_id), str(spec.version))
                if key in parsed:
                    raise AdapterError(f"Duplicate convention {spec.reference} in mapping")
                parsed[key] = spec

        self._specs: tuple[ConventionSpec, ...] = tuple(
            parsed[k] for k in sorted(parsed)
        )

    def list_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> tuple[ConventionSpec, ...]:
        if family is None:
            return self._specs
        target = ConventionFamily(family)
        return tuple(spec for spec in self._specs if spec.family == target)
