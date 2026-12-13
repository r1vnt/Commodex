"""External rule identities. Aggregation and exemptions require portfolio context."""

from dataclasses import dataclass

from ..identifiers import _text
from .enums import PositionRuleType


@dataclass(frozen=True, slots=True)
class PositionLimitReference:
    rule_id: str
    rule_type: PositionRuleType = PositionRuleType.POSITION_LIMIT
    provider_id: str | None = None
    version: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        object.__setattr__(self, "rule_type", PositionRuleType(self.rule_type))
        for name in ("provider_id", "version"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _text(value, name))
