"""Signed-position arithmetic and vector inventory predicates."""
from decimal import Decimal as D
import pytest

from commodex.core.units.types import PositionQuantity, ExposureQuantity, PhysicalQuantity
from commodex.core.units.registry import Q_, ureg
from commodex.core.units.composition import MaterialComposition, MaterialProperties


def test_wrapper_arithmetic_preserves_roles_and_metadata():
    position = PositionQuantity(-2, 'kg', instrument_id='test')
    assert position.units == ureg.kg
    assert position.dimensionality == ureg.kg.dimensionality
    assert abs(position).magnitude == 2
    assert abs(position).instrument_id == 'test'
    with pytest.raises(TypeError):
        position - PhysicalQuantity(1, 'kg')
    for invalid in (True, object()):
        assert position.__mul__(invalid) is NotImplemented
        assert position.__truediv__(invalid) is NotImplemented


@pytest.mark.parametrize('cls', [PositionQuantity, ExposureQuantity])
@pytest.mark.parametrize('values,long', [([1, 2], True), ([0, 1], False), ([], False), ([-1, 1], False)])
@pytest.mark.parametrize('array', [False, True])
def test_vector_long_predicates_require_every_element_positive(cls, values, long, array):
    np = pytest.importorskip("numpy")
    raw = np.array(values) if array else values
    quantity = cls(Q_(raw, 'kg'))
    assert quantity.is_long is long


@pytest.mark.parametrize('values,flat', [([0, 0], True), ([0, 1], False), ([], True)])
@pytest.mark.parametrize('array', [False, True])
def test_vector_flat_predicate_uses_all_elements(values, flat, array):
    np = pytest.importorskip("numpy")
    raw = np.array(values) if array else values
    quantity = PositionQuantity(Q_(raw, 'kg'))
    assert quantity.is_flat is flat


def test_composition_basis_explicitly_matches_tagged_feedstock():
    composition = MaterialComposition(components={'Fe': D('.4')}, basis='dry')
    assert composition.contained_mass(Q_(D(10), 'dmt'), 'Fe', input_basis='dry', target_unit='kg').magnitude == 4000


def test_material_porosity_and_molar_purity_accounting():
    material = MaterialProperties(density=Q_(1000, 'kg/m^3'), bulk_density=Q_(800, 'kg/m^3'), porosity=D('.2'),
                                  molar_mass=Q_(D('.1'), 'kg/mol'), purity=D('.5'))
    assert material.moles_to_mass(Q_(D(2), 'mol'), active_only=False).magnitude == D('.2')
    blend = material.blend_with(material, self_mass_fraction=D('.5'))
    assert blend.density.magnitude == 1000
    assert blend.bulk_density.magnitude == 800
