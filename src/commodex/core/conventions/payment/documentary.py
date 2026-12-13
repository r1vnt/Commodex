"""Documentary payment conventions: letters of credit, documentary collections, and CAD."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .enums import DocumentaryCollectionType, LetterOfCreditType

__all__ = [
    "CashAgainstDocumentsRule",
    "DocumentaryCollectionConvention",
    "LetterOfCreditConvention",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _docs(values: Iterable[str], name: str) -> tuple[str, ...]:
    if isinstance(values, str):
        raise TypeError(f"{name} must be a sequence of document names")
    return tuple(_text(item, name) for item in values)


def _nonneg_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


@dataclass(frozen=True, slots=True)
class LetterOfCreditConvention:
    """Documentary letter-of-credit payment convention (sight, usance, standby, revolving)."""

    lc_type: LetterOfCreditType | str = LetterOfCreditType.SIGHT
    irrevocable: bool = True
    confirmed: bool = False
    usance_days: int = 0
    required_documents: Iterable[str] = ()
    presentation_period_days: int | None = None
    rules_standard: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        lc_type = LetterOfCreditType(self.lc_type)
        object.__setattr__(self, "lc_type", lc_type)
        if type(self.irrevocable) is not bool or type(self.confirmed) is not bool:
            raise TypeError("irrevocable and confirmed must be bools")
        usance = _nonneg_int(self.usance_days, "usance_days")
        if lc_type is LetterOfCreditType.USANCE and usance == 0:
            raise ValueError("USANCE letter of credit requires usance_days > 0")
        object.__setattr__(
            self, "required_documents", _docs(self.required_documents, "required_documents")
        )
        if self.presentation_period_days is not None:
            _nonneg_int(self.presentation_period_days, "presentation_period_days")
        if self.rules_standard is not None:
            object.__setattr__(self, "rules_standard", _text(self.rules_standard, "rules_standard"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class DocumentaryCollectionConvention:
    """Bank-intermediated documentary collection terms (D/P or D/A)."""

    collection_type: DocumentaryCollectionType | str = (
        DocumentaryCollectionType.DOCUMENTS_AGAINST_PAYMENT
    )
    tenor_days: int = 0
    required_documents: Iterable[str] = ()
    rules_standard: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        ctype = DocumentaryCollectionType(self.collection_type)
        object.__setattr__(self, "collection_type", ctype)
        tenor = _nonneg_int(self.tenor_days, "tenor_days")
        if ctype is DocumentaryCollectionType.DOCUMENTS_AGAINST_ACCEPTANCE and tenor == 0:
            raise ValueError("DOCUMENTS_AGAINST_ACCEPTANCE requires tenor_days > 0")
        object.__setattr__(
            self, "required_documents", _docs(self.required_documents, "required_documents")
        )
        if self.rules_standard is not None:
            object.__setattr__(self, "rules_standard", _text(self.rules_standard, "rules_standard"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class CashAgainstDocumentsRule:
    """Cash against documents (CAD) payment requirement terms."""

    required_documents: Iterable[str]
    payment_lag_business_days: int = 0
    description: str = ""

    def __post_init__(self) -> None:
        docs = _docs(self.required_documents, "required_documents")
        if not docs:
            raise ValueError("CashAgainstDocumentsRule requires at least one required document")
        object.__setattr__(self, "required_documents", docs)
        _nonneg_int(self.payment_lag_business_days, "payment_lag_business_days")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
