"""Rule references and optional restrictions on Calendar amendments."""

from dataclasses import dataclass
from datetime import date

from ....core.calendar.lifecycle.enums import AnchorType
from ....core.calendar.lifecycle.types import ContractAnchor, ContractDateRule
from ..identifiers import _text
from .enums import AmendmentPolicy, ContractEventType, LifecycleEvent


@dataclass(frozen=True, slots=True)
class LifecycleRule:
    """Select a Calendar rule by identity or declare a fixed contractual date."""

    event: LifecycleEvent
    rule_id: str
    occurrence_index: int = 0
    fixed_date: date | None = None
    amendment_policy: AmendmentPolicy | None = None

    def __post_init__(self):
        object.__setattr__(self, "event", LifecycleEvent(self.event))
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        if type(self.occurrence_index) is not int or self.occurrence_index < 0:
            raise ValueError("Expected a non-negative occurrence index")
        if self.fixed_date is not None and type(self.fixed_date) is not date:
            raise TypeError("Expected a calendar date")
        if self.amendment_policy is not None:
            object.__setattr__(self, "amendment_policy", AmendmentPolicy(self.amendment_policy))

    @property
    def event_type(self) -> ContractEventType:
        return ContractEventType(self.event.value)

    def resolve(self, product_id, snapshot, *, on_date, as_of=None, recorded_as_of=None):
        if self.fixed_date is not None:
            return ContractDateRule(
                self.rule_id, product_id, self.event_type,
                anchor=ContractAnchor(AnchorType.EXPLICIT_DATE, self.fixed_date),
                occurrence_index=self.occurrence_index,
                amendment_policy=self.amendment_policy or AmendmentPolicy.RECALCULATE,
            )
        rule = snapshot.get_rule(self.rule_id, on_date=on_date, as_of=as_of,
                                 recorded_as_of=recorded_as_of)
        if (rule.product_id, rule.event_type, rule.occurrence_index) != (
            product_id, self.event_type, self.occurrence_index
        ):
            raise ValueError(f"Calendar rule {self.rule_id} does not match the product event")
        if self.amendment_policy is not None and rule.amendment_policy != self.amendment_policy:
            raise ValueError(f"Conflicting amendment policy for {self.rule_id}")
        return rule
