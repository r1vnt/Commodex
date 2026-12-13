"""Commercial payment terms referencing Core payment conventions."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.payment import (
    CashAgainstDocumentsRule,
    DocumentaryCollectionConvention,
    LetterOfCreditConvention,
    PaymentAnchorType,
    PaymentLagRule,
    PaymentTermType,
    PaymentTermsRule,
)
from ..identifiers import _text

__all__ = [
    "ContractualPaymentTerms",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class ContractualPaymentTerms:
    """Declarative contractual payment terms referencing Core payment convention rules."""

    term_type: PaymentTermType | str
    payment_terms_rule: PaymentTermsRule | None = None
    lag_rule: PaymentLagRule | None = None
    anchor: PaymentAnchorType | str | None = None
    payment_calendar_id: str | None = None
    letter_of_credit: LetterOfCreditConvention | None = None
    documentary_collection: DocumentaryCollectionConvention | None = None
    cash_against_documents: CashAgainstDocumentsRule | None = None
    provisional_payment_permitted: bool = False
    convention_id: str | None = None

    def __post_init__(self) -> None:
        term = PaymentTermType(self.term_type)
        object.__setattr__(self, "term_type", term)
        if self.payment_terms_rule is not None:
            if not isinstance(self.payment_terms_rule, PaymentTermsRule):
                raise TypeError("payment_terms_rule must be a PaymentTermsRule")
            if self.payment_terms_rule.term_type != term:
                raise ValueError("term_type conflicts with payment_terms_rule.term_type")
        if self.lag_rule is not None and not isinstance(self.lag_rule, PaymentLagRule):
            raise TypeError("lag_rule must be a PaymentLagRule")
        if self.anchor is not None:
            object.__setattr__(self, "anchor", PaymentAnchorType(self.anchor))
        object.__setattr__(self, "payment_calendar_id", _opt_text(self.payment_calendar_id, "payment_calendar_id"))
        if self.letter_of_credit is not None and not isinstance(self.letter_of_credit, LetterOfCreditConvention):
            raise TypeError("letter_of_credit must be a LetterOfCreditConvention")
        if self.documentary_collection is not None and not isinstance(
            self.documentary_collection, DocumentaryCollectionConvention
        ):
            raise TypeError("documentary_collection must be a DocumentaryCollectionConvention")
        if self.cash_against_documents is not None and not isinstance(
            self.cash_against_documents, CashAgainstDocumentsRule
        ):
            raise TypeError("cash_against_documents must be a CashAgainstDocumentsRule")
        if type(self.provisional_payment_permitted) is not bool:
            raise TypeError("provisional_payment_permitted must be bool")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
