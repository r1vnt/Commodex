"""Physical trade documentary obligation specifications."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.delivery import (
    DeliveryDocumentRequirement,
    DeliveryDocumentationConvention,
    DocumentCategory,
)
from ..identifiers import _text

__all__ = [
    "DocumentaryRequirementsSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class DocumentaryRequirementsSpecification:
    """Declarative documentary obligations for physical commodity trades."""

    required_categories: tuple[DocumentCategory, ...] = ()
    document_requirements: tuple[DeliveryDocumentRequirement, ...] = ()
    documentation_convention: DeliveryDocumentationConvention | None = None
    presentation_deadline_days: int | None = None
    electronic_documents_permitted: bool = True
    letter_of_indemnity_permitted: bool = False
    convention_id: str | None = None

    def __post_init__(self) -> None:
        cats = tuple(dict.fromkeys(DocumentCategory(c) for c in self.required_categories))
        reqs = tuple(self.document_requirements)
        if any(not isinstance(r, DeliveryDocumentRequirement) for r in reqs):
            raise TypeError("document_requirements must contain DeliveryDocumentRequirement instances")
        if self.documentation_convention is not None and not isinstance(
            self.documentation_convention, DeliveryDocumentationConvention
        ):
            raise TypeError("documentation_convention must be a DeliveryDocumentationConvention")
        if not cats and not reqs and self.documentation_convention is None:
            raise ValueError(
                "DocumentaryRequirementsSpecification requires required_categories, "
                "document_requirements, or documentation_convention"
            )
        object.__setattr__(self, "required_categories", cats)
        object.__setattr__(self, "document_requirements", reqs)
        if self.presentation_deadline_days is not None:
            if (
                isinstance(self.presentation_deadline_days, bool)
                or not isinstance(self.presentation_deadline_days, int)
                or self.presentation_deadline_days < 0
            ):
                raise ValueError("presentation_deadline_days must be a non-negative integer")
        if type(self.electronic_documents_permitted) is not bool:
            raise TypeError("electronic_documents_permitted must be bool")
        if type(self.letter_of_indemnity_permitted) is not bool:
            raise TypeError("letter_of_indemnity_permitted must be bool")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))

    @property
    def all_required_categories(self) -> tuple[DocumentCategory, ...]:
        cats: list[DocumentCategory] = list(self.required_categories)
        for req in self.document_requirements:
            if req.mandatory:
                cats.append(req.category)
        if self.documentation_convention is not None:
            for req in self.documentation_convention.requirements:
                if req.mandatory:
                    cats.append(req.category)
        return tuple(dict.fromkeys(cats))
