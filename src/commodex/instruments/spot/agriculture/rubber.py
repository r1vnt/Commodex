"""Natural rubber with contractual grade references and physical form."""

from dataclasses import dataclass

from ....core.units.assays.agriculture.rubber import RubberQualitySpec
from ...specifications.identifiers import _text
from .common import AgriculturalSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class RubberSpot(AgriculturalSpot):
    form: str
    quality_types = (RubberQualitySpec,)

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "form", _text(self.form, "rubber form"))
