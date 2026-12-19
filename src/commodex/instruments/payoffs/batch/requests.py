"""One independent scalar evaluation. Supply immutable contexts for parallel work."""
from dataclasses import dataclass
from ...specifications.identifiers import _text


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffRequest:
    request_id: str
    payoff: object
    context: object = None

    def __post_init__(self):
        object.__setattr__(self, "request_id", _text(self.request_id, "request_id"))
