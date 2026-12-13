"""Contract location selectors, with exclusions and suspensions taking precedence."""

from dataclasses import dataclass

from ....core.conventions import EffectivePeriod
from .._common import SpecificationContext
from ..identifiers import ContractId, LocationId, _text
from .enums import DeliveryPointType
from .location_registry import LocationRegistry, _active


@dataclass(frozen=True, slots=True)
class LocationEligibility:
    """Select one point, group or region, optionally restricted to a facility type."""

    location_id: LocationId | None = None
    group_id: str | None = None
    region_id: str | None = None
    location_type: DeliveryPointType | None = None
    primary: bool = False
    effective_period: EffectivePeriod = EffectivePeriod()
    contract_id: ContractId | None = None

    def __post_init__(self):
        if sum(x is not None for x in (self.location_id, self.group_id, self.region_id)) != 1:
            raise ValueError("Select exactly one location, group or region")
        if self.location_id is not None:
            object.__setattr__(self, "location_id", LocationId(self.location_id))
        for name in ("group_id", "region_id"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.location_type is not None:
            object.__setattr__(self, "location_type", DeliveryPointType(self.location_type))
        if self.contract_id is not None:
            object.__setattr__(self, "contract_id", ContractId(self.contract_id))
        if type(self.primary) is not bool or not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("Expected boolean primary and EffectivePeriod")

    def matches(self, point, registry, context):
        if self.location_type is not None and point.location_type != self.location_type:
            return False
        if self.location_id is not None and point.location_id != self.location_id:
            return False
        if self.group_id is not None and point.location_id not in registry.get_group(self.group_id).location_ids:
            return False
        if self.region_id is not None and self.region_id not in point.region_ids:
            return False
        if self.contract_id is not None and context.contract_id not in (None, self.contract_id):
            return False
        if not _active(self.effective_period, context.effective_date):
            return False
        if self.contract_id is not None and context.contract_id is None:
            raise ValueError("Contract-specific location terms require contract_id")
        return True


@dataclass(frozen=True, slots=True)
class EligibleLocations:
    approvals: tuple[LocationEligibility, ...]
    exclusions: tuple[LocationEligibility, ...] = ()

    def __post_init__(self):
        for name in ("approvals", "exclusions"):
            rules = tuple(getattr(self, name))
            if not all(isinstance(r, LocationEligibility) for r in rules):
                raise TypeError("Expected LocationEligibility records")
            object.__setattr__(self, name, rules)
        if not self.approvals:
            raise ValueError("At least one approved location selector is required")

    def validate(self, registry: LocationRegistry):
        for rule in (*self.approvals, *self.exclusions):
            if rule.location_id is not None:
                point = registry.get(rule.location_id)
                if rule.location_type not in (None, point.location_type):
                    raise ValueError("Location does not match the required facility type")
            elif rule.group_id is not None:
                registry.get_group(rule.group_id)
            elif not any(rule.region_id in p.region_ids for p in registry.points):
                raise ValueError(f"Unknown region {rule.region_id}")

    def _priority(self, point, registry, context):
        if context.location_id not in (None, point.location_id):
            return None
        matches = [r for r in self.approvals if r.matches(point, registry, context)]
        if not matches or any(r.matches(point, registry, context) for r in self.exclusions):
            return None
        if registry.is_suspended(point.location_id, context.effective_date):
            return None
        if point.eligible_commodity_ids:
            if context.commodity_id is None:
                raise ValueError("Commodity-restricted locations require commodity_id")
            if context.commodity_id not in point.eligible_commodity_ids:
                return None
        return 0 if any(r.primary for r in matches) else 1

    def is_eligible(self, location_id, registry, context=SpecificationContext()) -> bool:
        return self._priority(registry.get(location_id), registry, context) is not None

    def list_eligible(self, registry, context=SpecificationContext(), *, location_type=None, primary=None):
        """Primary points first, then alternatives, ordered by stable location ID."""
        self.validate(registry)
        kind = DeliveryPointType(location_type) if location_type is not None else None
        choices = []
        for point in registry.points:
            if kind is not None and point.location_type != kind:
                continue
            priority = self._priority(point, registry, context)
            if priority is not None and (primary is None or primary == (priority == 0)):
                choices.append((priority, point.location_id, point))
        return tuple(point for _, _, point in sorted(choices))

    def resolve(self, registry, context=SpecificationContext()):
        choices = self.list_eligible(registry, context)
        if not choices:
            raise LookupError("No eligible delivery location")
        if len(choices) > 1:
            first, second = choices[:2]
            if self._priority(first, registry, context) == self._priority(second, registry, context):
                raise ValueError("Ambiguous location selection. Supply location_id")
        return choices[0]
