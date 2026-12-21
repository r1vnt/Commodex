"""Negotiated documents are references only. Their legal effect is externally determined."""

from dataclasses import dataclass

from ...specifications.identifiers import _text


@dataclass(frozen=True, slots=True, kw_only=True)
class NegotiatedTerms:
    agreement_reference: str
    document_references: tuple[str, ...] = ()
    assignment_reference: str | None = None
    novation_reference: str | None = None

    def __post_init__(self):
        for name in ("agreement_reference", "assignment_reference", "novation_reference"):
            value = getattr(self, name)
            if name == "agreement_reference" or value is not None:
                object.__setattr__(self, name, _text(value, name))
        if isinstance(self.document_references, str):
            raise TypeError("Supply a collection of document references")
        object.__setattr__(self, "document_references", tuple(
            _text(ref, "document") for ref in self.document_references
        ))
