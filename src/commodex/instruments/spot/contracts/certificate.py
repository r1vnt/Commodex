"""Transfer of registered allowances and certificates."""

from dataclasses import dataclass

from ...specifications.identifiers import _text


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificateTransfer:
    registry_id: str
    entitlement_reference: str
    receiving_account: str

    def __post_init__(self):
        for name in ("registry_id", "entitlement_reference", "receiving_account"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
