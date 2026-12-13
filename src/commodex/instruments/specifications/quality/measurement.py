"""Unit conversion with explicit analytical basis and method compatibility."""

from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from ....core.conventions.quality import QualityMeasurementBasisRule
from ..identifiers import _text
from ..quotation.validation import decimal

# Core quality profile labels, expressed using the corresponding Units definitions.
_LABELS = {
    "%": ("percent", None), "pct": ("percent", None),
    "pct_wt": ("percent", "mass"), "mass_percent": ("percent", "mass"),
    "pct_vol": ("percent", "volume"), "volume_percent": ("percent", "volume"),
    "mol_pct": ("percent", "mole"), "mole_percent": ("percent", "mole"),
    "mass_fraction": ("dimensionless", "mass"), "volume_fraction": ("dimensionless", "volume"),
    "mole_fraction": ("dimensionless", "mole"), "mg/kg": ("mg/kg", "mass"),
    "degAPI": ("api_gravity", None),
}


class IncompatibleMeasurement(ValueError):
    """Evidence cannot be compared on the stated basis."""


@lru_cache(maxsize=256)
def _unit(label):
    from ....core.units import Q_

    name, inferred = _LABELS.get(label, (label, None))
    return Q_(Decimal(1), name).units, inferred


def measurement_terms(unit, basis):
    label = _text(unit, "unit")
    _, inferred = _unit(label)
    if basis is not None and not isinstance(basis, QualityMeasurementBasisRule):
        basis = _text(basis, "basis")
    if inferred and isinstance(basis, str) and basis in ("mass", "volume", "mole") and basis != inferred:
        raise ValueError("Unit conflicts with measurement basis")
    return label, basis or inferred


@dataclass(frozen=True, slots=True)
class QualityMeasurement:
    value: Decimal
    unit: str
    basis: str | QualityMeasurementBasisRule | None = None

    def __post_init__(self):
        unit, basis = measurement_terms(self.unit, self.basis)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "basis", basis)
        object.__setattr__(self, "value", decimal(self.value, "measurement"))

    def value_in(self, unit, basis=None):
        from ....core.units import Q_

        unit, basis = measurement_terms(unit, basis)
        source, source_kind = _unit(self.unit)
        target, target_kind = _unit(unit)
        if self.basis != basis or source_kind and target_kind and source_kind != target_kind:
            raise IncompatibleMeasurement("Different or missing analytical basis")
        if source == target:
            return self.value
        if not source.is_compatible_with(target):
            raise IncompatibleMeasurement("Incompatible measurement units")
        if not source.dimensionality:
            if basis is None:
                raise IncompatibleMeasurement("Fraction conversions require a declared basis")
            # Use Core's individual base scales to avoid a rounded ppm/percent ratio.
            src = Q_(self.value, source).to_base_units()
            dst = Q_(Decimal(1), target).to_base_units()
            return src.magnitude / dst.magnitude
        return Q_(self.value, source).to(target).magnitude
