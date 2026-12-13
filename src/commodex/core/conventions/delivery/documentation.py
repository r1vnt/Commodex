"""Contractual delivery documentation requirements and verification."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import cast

from .enums import DocumentCategory, PartyRole

__all__ = [
    "DeliveryDocumentRequirement",
    "DeliveryDocumentationConvention",
    "validate_delivery_documents",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class DeliveryDocumentRequirement:
    """One required or optional document category for physical delivery discharge."""

    category: DocumentCategory | str
    mandatory: bool = True
    custom_name: str | None = None
    issuer: PartyRole | str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        cat = DocumentCategory(self.category)
        object.__setattr__(self, "category", cat)
        if type(self.mandatory) is not bool:
            raise TypeError("mandatory must be a bool")
        custom = _opt_text(self.custom_name, "custom_name")
        if cat is DocumentCategory.CUSTOM and custom is None:
            raise ValueError("custom_name is required when category='custom'")
        object.__setattr__(self, "custom_name", custom)
        if self.issuer is not None:
            object.__setattr__(self, "issuer", PartyRole(self.issuer))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @property
    def identifier(self) -> str:
        return self.custom_name if self.custom_name is not None else cast(DocumentCategory, self.category).value


@dataclass(frozen=True, slots=True)
class DeliveryDocumentationConvention:
    """Collection of required contractual delivery document categories."""

    requirements: Iterable[DeliveryDocumentRequirement | DocumentCategory | str] = ()
    allow_electronic_documents: bool = True
    presentation_deadline_days: int | None = None
    description: str = ""

    def __post_init__(self) -> None:
        if isinstance(self.requirements, str):
            raise TypeError("requirements must be an iterable of document requirements")
        reqs: list[DeliveryDocumentRequirement] = []
        seen: set[str] = set()
        for item in self.requirements:
            req = (
                DeliveryDocumentRequirement(item)
                if isinstance(item, (DocumentCategory, str))
                else item
            )
            if not isinstance(req, DeliveryDocumentRequirement):
                raise TypeError("requirements must contain DeliveryDocumentRequirement items")
            if req.identifier in seen:
                raise ValueError(f"Duplicate document requirement {req.identifier!r}")
            seen.add(req.identifier)
            reqs.append(req)
        object.__setattr__(self, "requirements", tuple(reqs))
        if type(self.allow_electronic_documents) is not bool:
            raise TypeError("allow_electronic_documents must be a bool")
        if self.presentation_deadline_days is not None:
            if (
                isinstance(self.presentation_deadline_days, bool)
                or not isinstance(self.presentation_deadline_days, int)
                or self.presentation_deadline_days < 0
            ):
                raise ValueError("presentation_deadline_days must be a non-negative integer")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

    @property
    def mandatory_documents(self) -> frozenset[str]:
        return frozenset(req.identifier for req in self.requirements if req.mandatory)


def validate_delivery_documents(
    convention: DeliveryDocumentationConvention,
    provided: Iterable[DocumentCategory | str],
) -> None:
    """Verify that all mandatory contractual document categories have been supplied."""
    if not isinstance(convention, DeliveryDocumentationConvention):
        raise TypeError("convention must be a DeliveryDocumentationConvention")
    if isinstance(provided, str):
        raise TypeError("provided must be a collection of document categories or identifiers")
    supplied = frozenset(
        item.value if isinstance(item, DocumentCategory) else item.strip()
        for item in provided
    )
    missing = sorted(doc for doc in convention.mandatory_documents if doc not in supplied)
    if missing:
        raise ValueError(f"Missing mandatory delivery documents: {', '.join(missing)}")
