"""Threshold-free characteristics. Units are examples and may be overridden.

The catalogue describes potential tests, not mandatory tests or official grades.
Composition definitions require explicit component specs from the user.
"""

from types import MappingProxyType

from .....core.conventions.quality import COMMODITY_QUALITY_PROFILES
from ..attributes import QualityAttributeSpec
from ..enums import QualityAttributeType
from . import (
    crude_oil,
    refined_products,
    natural_gas,
    lng,
    coal,
    metals,
    concentrates,
    agriculture,
    livestock,
    dairy,
    chemicals,
    fertilisers,
    nuclear,
    environmental,
    other,
)

_MODULES = (
    crude_oil,
    refined_products,
    natural_gas,
    lng,
    coal,
    metals,
    concentrates,
    agriculture,
    livestock,
    dairy,
    chemicals,
    fertilisers,
    nuclear,
    environmental,
    other,
)
QUALITY_PROFILES = MappingProxyType({
    commodity: MappingProxyType(dict(profile))
    for module in _MODULES for commodity, profile in module.PROFILES.items()
})


def get_quality_profile(commodity_id):
    return QUALITY_PROFILES[commodity_id]


def quality_attribute(commodity_id, attribute_id, **terms):
    """Build one requirement, retaining Core attribute labels where shared."""
    label = get_quality_profile(commodity_id)[attribute_id]
    if label in ("categorical", "documentary", "eligibility", "composition"):
        terms.setdefault("attribute_type", QualityAttributeType(label))
    else:
        terms.setdefault("unit", label)
        if attribute_id in ("dimensions", "staple_length", "granule_size", "fibre_diameter"):
            terms.setdefault("attribute_type", QualityAttributeType.PHYSICAL_DIMENSION)
    return QualityAttributeSpec(attribute_id, **terms)


__all__ = ["QUALITY_PROFILES", "get_quality_profile", "quality_attribute", "COMMODITY_QUALITY_PROFILES"]
