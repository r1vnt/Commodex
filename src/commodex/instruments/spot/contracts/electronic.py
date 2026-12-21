"""Evidence of an already executed electronic transaction."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..identifiers import TransactionId


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectronicTerms:
    platform_id: str
    transaction_id: TransactionId

    def __post_init__(self):
        object.__setattr__(self, "platform_id", _text(self.platform_id, "platform"))
        object.__setattr__(self, "transaction_id", TransactionId(self.transaction_id))
