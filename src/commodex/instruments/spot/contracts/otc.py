"""OTC legal references supplied by the contracting parties."""

from dataclasses import dataclass

from ...base.contract import MasterAgreementReference
from ...specifications.identifiers import _text


@dataclass(frozen=True, slots=True, kw_only=True)
class OTCTerms:
    confirmation_reference: str
    master_agreement: MasterAgreementReference | None = None

    def __post_init__(self):
        object.__setattr__(self, "confirmation_reference", _text(self.confirmation_reference, "confirmation"))
        if self.master_agreement is not None and not isinstance(self.master_agreement, MasterAgreementReference):
            raise TypeError("Expected a master agreement reference")
