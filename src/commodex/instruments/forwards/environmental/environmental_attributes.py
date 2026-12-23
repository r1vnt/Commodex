"""General environmental and sustainability attribute forwards.

For attributes without a dedicated family (plastic credits, biodiversity
units, water credits, sustainable aviation fuel certificates...). The
contract names the attribute type, the claims the buyer intends to make and
any attribute values a delivered batch must carry.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ...specifications.identifiers import _text
from ..commodity import references
from .common import CertificateBatch, EnvironmentalForward

__all__ = ["EnvironmentalAttributeForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentalAttributeForward(EnvironmentalForward):
    attribute_type: str
    claim_references: tuple[str, ...] = ()
    required_attributes: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        EnvironmentalForward.__post_init__(self)
        object.__setattr__(self, "attribute_type", _text(self.attribute_type, "attribute type"))
        object.__setattr__(self, "claim_references", references(self.claim_references, "claim"))
        required = {_text(k, "attribute"): _text(v, k) for k, v in dict(self.required_attributes).items()}
        object.__setattr__(self, "required_attributes", MappingProxyType(required))

    def extra_problems(self, batch: CertificateBatch) -> list[str]:
        return [f"{name} is {batch.attributes.get(name)}, not {value}"
                for name, value in self.required_attributes.items() if batch.attributes.get(name) != value]
