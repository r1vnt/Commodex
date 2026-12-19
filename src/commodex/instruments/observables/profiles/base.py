"""Advisory coverage. Only explicitly bound roles become contractual requirements."""
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from ..enums import ObservableType
from ..exceptions import ObservableDefinitionError
from ..requirements import ObservationRequirement, validate_requirement
from ..types import ObservableReference


class Coverage(StrEnum):
    COMMON = "common"
    CONTRACT_DEPENDENT = "contract_dependent"
    NOT_APPLICABLE = "not_normally_applicable"


@dataclass(frozen=True, slots=True)
class RequirementTemplate:
    role: str
    coverage: Coverage = Coverage.COMMON

    def __post_init__(self):
        if not isinstance(self.role, str) or not self.role.strip():
            raise ValueError("A template role is required")
        object.__setattr__(self, "coverage", Coverage(self.coverage))


common = RequirementTemplate


def conditional(role):
    return RequirementTemplate(role, Coverage.CONTRACT_DEPENDENT)


_FAMILIES = {
    "price": (ObservableType.PRICE, ObservableType.SETTLEMENT_PRICE, ObservableType.BENCHMARK,
              ObservableType.MARKET_QUOTE, ObservableType.INDEX),
    "flow": (ObservableType.FLOW, ObservableType.QUANTITY, ObservableType.PRODUCTION),
    "stock": (ObservableType.INVENTORY, ObservableType.QUANTITY, ObservableType.ENTITLEMENT),
    "quality": (ObservableType.QUALITY, ObservableType.ENVIRONMENTAL),
    "weather": (ObservableType.WEATHER,),
    "capacity": (ObservableType.CAPACITY,),
}


@dataclass(frozen=True, slots=True, init=False)
class ObservableProfile:
    profile_id: str
    sector: str
    templates: MappingProxyType

    def __init__(self, profile_id, sector, **templates):
        if any(not isinstance(v, str) or not v.strip() for v in (profile_id, sector)):
            raise ValueError("Profile ID and sector are required")
        if not templates or templates.keys() - _FAMILIES.keys():
            raise ValueError("Expected coverage axes from the commodity matrix")
        if not all(isinstance(v, RequirementTemplate) for v in templates.values()):
            raise TypeError("Expected requirement templates")
        object.__setattr__(self, "profile_id", profile_id)
        object.__setattr__(self, "sector", sector)
        object.__setattr__(self, "templates", MappingProxyType(templates))

    @property
    def coverage(self):
        return MappingProxyType({axis: self.templates[axis].coverage if axis in self.templates
                                 else Coverage.NOT_APPLICABLE for axis in _FAMILIES})

    def require(self, axis, reference, *, definition=None, **terms):
        """Bind a user reference, with optional definition compatibility checks."""
        if self.coverage[axis] == Coverage.NOT_APPLICABLE:
            raise ObservableDefinitionError(f"{axis} is outside the {self.profile_id} template")
        template = self.templates[axis]
        if isinstance(reference, str):
            reference = ObservableReference(observable_id=reference, observation_type=_FAMILIES[axis][0])
        if definition is not None:
            from ..validation import validate_definition
            validate_definition(definition, raise_on_error=True)
            if (definition.observable_id != reference.observable_id
                    or reference.version and reference.version != definition.version
                    or definition.observable_type not in _FAMILIES[axis]):
                raise ObservableDefinitionError("Incompatible profile definition")
        terms.setdefault("requirement_id", f"{self.profile_id}.{template.role}")
        requirement = ObservationRequirement(observable_reference=reference, **terms)
        report = validate_requirement(requirement)
        if not report.is_valid:
            raise ObservableDefinitionError("; ".join(issue.message for issue in report.errors))
        return requirement
