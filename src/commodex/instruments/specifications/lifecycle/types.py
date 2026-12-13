"""Select lifecycle rules without evaluating dates inside Specifications."""

from dataclasses import dataclass
from datetime import date

from ....core.calendar.expiry.rule_registry import registry_snapshot
from ....core.calendar.lifecycle.types import ContractDateRule, LifecycleDefinition
from ....core.calendar.types import DateRange, TimeInterval
from ..identifiers import ProductId, _text
from .amendments import LifecycleRule
from .enums import LifecycleEvent
from .listing import ListingSpecification
from .validation import validate_lifecycle_specification


@dataclass(frozen=True, slots=True)
class LifecycleSpecification:
    product_id: ProductId
    rules: tuple[LifecycleRule, ...] = ()
    listing: ListingSpecification | None = None
    observation_period: DateRange | TimeInterval | None = None
    version: str = "1"

    def __post_init__(self):
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(self, "rules", tuple(self.rules))
        self.validate()

    def validate(self) -> None:
        validate_lifecycle_specification(self)

    def get_rule(self, event: LifecycleEvent, occurrence_index: int = 0) -> LifecycleRule:
        key = LifecycleEvent(event), occurrence_index
        for rule in self.rules:
            if (rule.event, rule.occurrence_index) == key:
                return rule
        raise KeyError(key)

    def resolve_listings(self, **context):
        if self.listing is None:
            raise ValueError("No contract listing specified")
        return self.listing.resolve(str(self.product_id), **context)

    def calendar_definition(self, **options) -> LifecycleDefinition:
        """Build a Core definition, with optional Calendar windows and constraints."""
        return LifecycleDefinition(str(self.product_id), tuple(rule.rule_id for rule in self.rules),
                                   version=self.version, **options)

    def resolve_rules(self, *, on_date: date, registry=None, as_of=None,
                      recorded_as_of=None) -> tuple[ContractDateRule, ...]:
        """Bind all references against one Calendar registry snapshot."""
        snapshot = registry_snapshot(registry)
        return tuple(rule.resolve(str(self.product_id), snapshot, on_date=on_date, as_of=as_of,
                                  recorded_as_of=recorded_as_of) for rule in self.rules)
