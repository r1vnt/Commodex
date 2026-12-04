"""Class-local guards remain valid independently of the shared assay wrapper."""
from inspect import unwrap
import pytest
from commodex.core.units.registry import ureg
from commodex.core.units.assays.energy.bitumen import BitumenAssay
from commodex.core.units.assays.energy.coal import CoalAssay
from commodex.core.units.assays.energy.petcoke import PetcokeAssay
from commodex.core.units.assays.energy.petroleum import CrudeAssay
from tests.core.units.assays.energy.test_fuel_accounting import bio, ngl

Q = ureg.Quantity


@pytest.mark.parametrize('model', [bio(), ngl(), BitumenAssay('bitumen', 1020)])
def test_class_local_temperature_guard(model):
    local = unwrap(type(model).volume_correction_factor)
    for kwargs in ({}, {'ref_temp_c': float('inf')}):
        with pytest.raises(ValueError, match='Temperatures must be finite'):
            local(model, float('inf') if not kwargs else 20, **kwargs)


def test_petcoke_local_mass_requires_quantity():
    model = PetcokeAssay('coke', 7500, 8000)
    with pytest.raises(TypeError):
        unwrap(PetcokeAssay.mass_at_moisture)(model, 100, 10)


def test_petcoke_individual_proximate_limits_imply_positive_fixed_carbon():
    model = PetcokeAssay('maximum permitted VM and ash', 7500, 8000,
                         volatile_matter_db_pct=25, ash_db_pct=15)
    assert model.fixed_carbon_db_pct == 60
    for kwargs in ({'volatile_matter_db_pct': 25.01}, {'ash_db_pct': 15.01}):
        with pytest.raises(ValueError):
            PetcokeAssay('out of range', 7500, 8000, **kwargs)


def test_gad_benchmark_rebases_and_bulk_contaminants_blend():
    coal = CoalAssay(gad_kcal_per_kg=6500, inherent_moisture_pct=3, total_moisture_pct=10)
    assert coal.gar_kcal_per_kg == pytest.approx(6500 * 90 / 97)
    with pytest.raises(ValueError, match='inherent_moisture'):
        CoalAssay(gad_kcal_per_kg=6500)
    crude = CrudeAssay(api_gravity=30, sulfur_percentage=1, tan=2)
    mixed = crude.blend_with(crude, self_volume_fraction=.5)
    assert mixed.tan == pytest.approx(2)
