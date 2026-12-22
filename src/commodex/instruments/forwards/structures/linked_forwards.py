"""Linked forwards: contractually related obligations that remain separate contracts.

A link records how two legs relate (a hedge, a back-to-back pair, a chain
of sales, a conditional or replacement contract) and the contractual
reference that creates the relationship. A link never merges the legs and
never creates a netting right.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .multi_leg import ForwardStructure, StructureKind, _require

__all__ = ["ForwardLink", "LinkRelation", "linked_forwards", "links_of"]


class LinkRelation(StrEnum):
    BACK_TO_BACK = "back_to_back"
    HEDGE = "hedge"
    CHAIN = "chain"
    CONDITIONAL = "conditional"
    REPLACEMENT = "replacement"
    NOMINATED_AGAINST = "nominated_against"


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardLink:
    link_id: str
    from_leg: str
    to_leg: str
    relation: LinkRelation
    reference: str

    def __post_init__(self):
        for name in ("link_id", "from_leg", "to_leg", "reference"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "relation", LinkRelation(self.relation))
        if self.from_leg == self.to_leg:
            raise ForwardValidationError("A link joins two different legs")


def linked_forwards(structure_id: str, legs, links, *, kind=StructureKind.LINKED_FORWARDS, **options):
    legs, links = tuple(legs), tuple(links)
    ids = {leg.leg_id for leg in legs}
    _require(links and all(isinstance(link, ForwardLink) for link in links), "Supply at least one link")
    for link in links:
        _require({link.from_leg, link.to_leg} <= ids, f"Link {link.link_id} names an unknown leg")
    _require(len({link.link_id for link in links}) == len(links), "Repeated link id")
    attributes = dict(options.pop("attributes", {}), links=links)
    return ForwardStructure(structure_id=structure_id, kind=kind, legs=legs, attributes=attributes, **options)


def links_of(structure: ForwardStructure, leg_id: str):
    return tuple(link for link in structure.attributes.get("links", ())
                 if leg_id in (link.from_leg, link.to_leg))
