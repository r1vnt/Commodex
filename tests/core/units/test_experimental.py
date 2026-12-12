"""Tests for the Experimental interface tier (commodex.core.units.experimental)."""
from decimal import Decimal as D
import pytest

import commodex.core.units.experimental as core_experimental
import commodex.core.units as u
from commodex.core.units import experimental


def test_experimental_tier_exports_and_policy_gated_viscosity():
    assert experimental.INTERFACE_LEVEL == "experimental"
    assert experimental.__all__ == core_experimental.__all__
    assert len(experimental.__all__) == len(set(experimental.__all__))
    assert not (set(experimental.__all__) & set(u.__all__))
    for name in experimental.__all__:
        assert getattr(experimental, name) is getattr(core_experimental, name)

    # Kinematic -> dynamic works under default STRICT policy
    dyn = experimental.convert_viscosity(
        u.Q_(D("10"), "centistokes"),
        "centipoise",
        density=u.Q_(D("850"), "kg/m^3"),
    )
    assert dyn.magnitude == D("8.5")

    # Saybolt SUS requires RESEARCH or LEGACY policy
    with pytest.raises(u.StandardsApplicabilityError):
        experimental.convert_viscosity(u.Q_(D("20"), "centistokes"), "SUS", temperature=100.0)
    sus = experimental.convert_viscosity(
        u.Q_(D("20"), "centistokes"),
        "SUS",
        temperature=100.0,
        policy=u.ConversionPolicy.RESEARCH,
    )
    assert sus.magnitude > 50
