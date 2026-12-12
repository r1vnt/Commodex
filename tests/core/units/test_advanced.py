"""Tests for the Advanced interface tier (commodex.core.units.advanced)."""
import commodex.core.units.advanced as core_advanced
import commodex.core.units as u
from commodex.core.units import advanced


def test_advanced_tier_exports_match_core_and_do_not_overlap_public():
    assert advanced.INTERFACE_LEVEL == "advanced"
    assert advanced.__all__ == core_advanced.__all__
    assert len(advanced.__all__) == len(set(advanced.__all__))
    assert not (set(advanced.__all__) & set(u.__all__))
    for name in advanced.__all__:
        assert getattr(advanced, name) is getattr(core_advanced, name)
    assert advanced.calculate_z_factor(u.Q_(100, "kPa"), u.Q_(300, "K"), method="ideal") == 1.0
