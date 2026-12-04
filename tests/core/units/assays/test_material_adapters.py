"""Legacy adapters keep source assays immutable and preserve declared physical data."""
import commodex.core.units.provenance as _domain_provenance
from decimal import Decimal as D
import pytest
import commodex.core.units as u
from tests.core.units._family_contracts import specimens


@pytest.mark.parametrize('assay', specimens(), ids=lambda a:type(a).__name__)
def test_legacy_material_adapter_is_nondestructive(assay):
    before = _domain_provenance.compute_assay_fingerprint(assay)
    adapted = u.MaterialSpec.from_assay(assay)
    assert isinstance(adapted,u.MaterialSpec)
    assert adapted.name == getattr(assay,'name',type(assay).__name__)
    assert _domain_provenance.compute_assay_fingerprint(assay) == before
    assert u.MaterialSpec.from_assay(adapted) is adapted
    density = adapted.properties.density or adapted.properties.bulk_density
    if density is not None:
        mass = adapted.volume_to_mass(u.Q_(D(2),'m^3'),use_bulk=adapted.properties.density is None)
        assert mass.to('kg').magnitude == density.to('kg/m^3').magnitude*2
        assert adapted.mass_to_volume(mass,use_bulk=adapted.properties.density is None).to('m^3').magnitude == 2
