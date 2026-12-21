"""Minor metals identified by supplied commodity, material form and specification."""

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ...specifications.quantity.lot_size import LotSizeSpecification
from ..exceptions import SpotValidationError
from .common import MetalSpot, fraction


@dataclass(frozen=True, slots=True, kw_only=True)
class MinorMetalSpot(MetalSpot):
    form: str
    purity_fraction: Decimal
    lot_size: LotSizeSpecification

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "form", _text(self.form, "metal form"))
        object.__setattr__(self, "purity_fraction", fraction(self.purity_fraction, "purity"))
        if not self.purity_fraction or not isinstance(self.lot_size, LotSizeSpecification):
            raise SpotValidationError("Supply positive purity and a lot specification")
"""Minor metals identified by supplied commodity, material form and specification."""

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ...specifications.quantity.lot_size import LotSizeSpecification
from ..exceptions import SpotValidationError
from .common import MetalSpot, fraction


@dataclass(frozen=True, slots=True, kw_only=True)
class MinorMetalSpot(MetalSpot):
    form: str
    purity_fraction: Decimal
    lot_size: LotSizeSpecification

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "form", _text(self.form, "metal form"))
        object.__setattr__(self, "purity_fraction", fraction(self.purity_fraction, "purity"))
        if not self.purity_fraction or not isinstance(self.lot_size, LotSizeSpecification):
            raise SpotValidationError("Supply positive purity and a lot specification")
