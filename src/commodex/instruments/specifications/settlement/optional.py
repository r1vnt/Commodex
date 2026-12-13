"""Alternative routes before any party has exercised an election."""

from dataclasses import dataclass

from ....core.conventions.settlement import AlternativeEligibilityRule
from ..identifiers import _text
from .enums import SettlementMethod
from .final_settlement import SettlementRoute


@dataclass(frozen=True, slots=True)
class SettlementOption(SettlementRoute):
    option_id: str

    def __post_init__(self):
        SettlementRoute.__post_init__(self)
        object.__setattr__(self, "option_id", _text(self.option_id, "option_id"))
        if self.method in (SettlementMethod.OPTIONAL, SettlementMethod.HYBRID):
            raise ValueError("An election option must select a concrete route")


@dataclass(frozen=True, slots=True)
class SettlementElectionPolicy:
    options: tuple[SettlementOption, ...]
    eligibility: AlternativeEligibilityRule
    default_option_id: str | None = None

    def __post_init__(self):
        options = tuple(self.options)
        if not all(isinstance(o, SettlementOption) for o in options):
            raise TypeError("Expected SettlementOption entries")
        if not isinstance(self.eligibility, AlternativeEligibilityRule):
            raise TypeError("Expected AlternativeEligibilityRule")
        ids = {o.option_id for o in options}
        if len(ids) < 2 or len(ids) != len(options):
            raise ValueError("An election requires at least two uniquely named options")
        if self.default_option_id is not None and self.default_option_id not in ids:
            raise ValueError("Unknown default settlement option")
        object.__setattr__(self, "options", options)
