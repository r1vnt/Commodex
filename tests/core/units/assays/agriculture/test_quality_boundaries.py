"""Quality blending identities and independently conserved constituent masses."""
import commodex.core.units.assays.agriculture.dairy as _domain_assays_agriculture_dairy
import commodex.core.units.assays.agriculture.oilseeds as _domain_assays_agriculture_oilseeds
import commodex.core.units.assays.agriculture.grains as _domain_assays_agriculture_grains
import commodex.core.units.assays.agriculture.fibres as _domain_assays_agriculture_fibres
import commodex.core.units.assays.agriculture.rubber as _domain_assays_agriculture_rubber
import commodex.core.units.assays.agriculture.rice as _domain_assays_agriculture_rice
from dataclasses import fields, replace
from decimal import Decimal as D
import pytest
import commodex.core.units as u


def qualities():
    return [_domain_assays_agriculture_grains.WheatQualitySpec(D(10),D(12)),_domain_assays_agriculture_grains.CornQualitySpec(moisture_pct=D(10)),
        _domain_assays_agriculture_oilseeds.SoybeanQualitySpec(moisture_pct=D(10),protein_pct=D(35),oil_content_pct=D(20)),
        _domain_assays_agriculture_grains.BarleyQualitySpec(D(10),D(12),D(98)),_domain_assays_agriculture_rice.RiceQualitySpec(milling_recovery_pct=D(70),head_rice_yield_pct=D(56)),
        _domain_assays_agriculture_fibres.CottonQualitySpec(staple_length_mm=D(28),micronaire=D(4),strength_gpt=D(30)),
        _domain_assays_agriculture_fibres.WoolQualitySpec(micron_diameter_um=D(20),vegetable_matter_pct=D(2),clean_yield_pct=D(65),staple_length_mm=D(90)),
        _domain_assays_agriculture_rubber.RubberQualitySpec(D('.1'),D('.5'),D('.5'),D(75)),_domain_assays_agriculture_dairy.MilkQualitySpec(D(4),D(3),D(5))]


@pytest.mark.parametrize('quality',qualities(),ids=lambda q:type(q).__name__)
@pytest.mark.parametrize('weight',[D(0),D('.25'),D('.5'),D(1)])
def test_blending_identical_quality_is_idempotent(quality,weight):
    blended = quality.blend_with(quality,self_mass_fraction=weight)
    for field in fields(quality):
        original,actual = getattr(quality,field.name),getattr(blended,field.name)
        if isinstance(original,(int,float,D)) and not isinstance(original,bool):
            assert float(actual) == pytest.approx(float(original),rel=2e-14)
        else:
            assert actual == original
    with pytest.raises(TypeError): quality.blend_with(object(),self_mass_fraction=weight)


@pytest.mark.parametrize('quality,changes,error', [
    (_domain_assays_agriculture_grains.WheatQualitySpec(D(10),D(12)),{'falling_number_s':54},ValueError),
    (_domain_assays_agriculture_grains.WheatQualitySpec(D(10),D(12)),{'wet_gluten_pct':5,'dry_gluten_pct':6},ValueError),
    (_domain_assays_agriculture_grains.WheatQualitySpec(D(10),D(12)),{'test_weight':1},TypeError),
    (_domain_assays_agriculture_grains.WheatQualitySpec(D(10),D(12)),{'test_weight':u.Q_(200,'kg/m^3')},ValueError),
    (_domain_assays_agriculture_grains.CornQualitySpec(moisture_pct=D(10)),{'heat_damaged_pct':2,'damaged_kernels_pct':1},ValueError),
    (_domain_assays_agriculture_grains.CornQualitySpec(moisture_pct=D(10)),{'test_weight_lb_per_bu':0},ValueError),
    (_domain_assays_agriculture_oilseeds.SoybeanQualitySpec(moisture_pct=D(10),protein_pct=D(35),oil_content_pct=D(20)),{'heat_damaged_pct':2,'damaged_beans_pct':1},ValueError),
    (_domain_assays_agriculture_grains.BarleyQualitySpec(D(10),D(12),D(98)),{'protein_dry_basis':1},TypeError),
    (_domain_assays_agriculture_rice.RiceQualitySpec(milling_recovery_pct=D(70),head_rice_yield_pct=D(56)),{'head_rice_basis':'invented'},ValueError),
    (_domain_assays_agriculture_dairy.MilkQualitySpec(D(4),D(3),D(5)),{'butterfat_pct':60,'protein_pct':30,'lactose_pct':10},ValueError),
    (_domain_assays_agriculture_fibres.WoolQualitySpec(micron_diameter_um=D(20),vegetable_matter_pct=D(2),clean_yield_pct=D(65),staple_length_mm=D(90)),{'clean_yield_pct':99,'vegetable_matter_pct':2},ValueError),
])
def test_inconsistent_quality_metadata_is_rejected(quality,changes,error):
    with pytest.raises(error): replace(quality,**changes)


def test_milk_component_masses_energy_and_standardisation_boundaries():
    milk = _domain_assays_agriculture_dairy.MilkQualitySpec(D(4),D(3),D(5))
    for quantity,kg in [(u.Q_(D(100),'kg'),D(100)),(u.Q_(D(1),'m^3'),D(1030))]:
        components = milk.component_masses(quantity)
        assert components['butterfat'].magnitude == kg*D('.04')
        assert components['protein'].magnitude == kg*D('.03')
        assert components['lactose'].magnitude == kg*D('.05')
        assert components['total_solids'].magnitude == kg*D('.1272')
        assert milk.energy_corrected_milk(quantity).magnitude == kg*(D('.383')*4+D('.242')*3+D('.7832'))/D('3.140')
    assert milk.pearson_square_fat_weights(milk,target_butterfat_pct=4) == (D('.5'),D('.5'))
    with pytest.raises(ValueError): milk.pearson_square_fat_weights(milk,target_butterfat_pct=3)
    with pytest.raises(ValueError): milk.pearson_square_fat_weights(replace(milk,butterfat_pct=D(2)),target_butterfat_pct=5)
    with pytest.raises(TypeError): milk.pearson_square_fat_weights(None,target_butterfat_pct=3)
    with pytest.raises(TypeError): milk.component_masses(1)


def test_soybean_constituents_and_foreign_matter_moisture_normalisation():
    quality = _domain_assays_agriculture_oilseeds.SoybeanQualitySpec(moisture_pct=D(20),protein_pct=D(35),oil_content_pct=D(20),
                                  basis_moisture_pct=D(10),foreign_material_pct=D(3))
    protein = quality.contained_protein_mass(u.Q_(D(1000),'kg'))
    assert protein.magnitude == D(1000)*35*80/90/100
    normalized = quality.normalized_mass(u.Q_(D(1000),'kg'),base_moisture_pct=10,base_foreign_material_pct=1)
    assert normalized.magnitude == D(980)*80/90
    with pytest.raises(TypeError): quality.compare_to_benchmark(None)
    wheat = _domain_assays_agriculture_grains.WheatQualitySpec(D(10),D(12))
    assert wheat.contained_protein_mass(u.Q_(D(100),'kg')).magnitude == wheat.protein_at_moisture_basis(10)
    with pytest.raises(TypeError): wheat.compare_to_benchmark(None)
    assert wheat.liquefaction_number is None
    with pytest.raises(ValueError): _domain_assays_agriculture_grains.CornQualitySpec(moisture_pct=D(10)).meets_aflatoxin_limit()


def test_wool_clean_mass_and_rubber_purity_balance():
    wool = _domain_assays_agriculture_fibres.WoolQualitySpec(micron_diameter_um=D(20),vegetable_matter_pct=D(2),clean_yield_pct=D(65),staple_length_mm=D(90))
    assert wool.grease_suint_moisture_loss_pct == 33
    assert wool.greasy_to_clean_mass(u.Q_(D(100),'kg')).magnitude == 65
    assert wool.clean_to_greasy_mass(u.Q_(D(65),'kg')).magnitude == 100
    assert wool.vegetable_matter_mass(u.Q_(D(100),'kg')).magnitude == 2
    rubber = _domain_assays_agriculture_rubber.RubberQualitySpec(D('.1'),D('.5'),D('.5'),D(75),nitrogen_pct=D('.2'),plasticity_retention_index=D(70))
    assert rubber.net_pure_elastomer_mass(u.Q_(D(100),'kg')).magnitude == D('98.9')
    with pytest.raises(ValueError): rubber.evaluate_iso2000_grade('invented')
    incomplete = rubber.blend_with(replace(rubber,nitrogen_pct=None,plasticity_retention_index=None),self_mass_fraction=D('.5'))
    assert incomplete.nitrogen_pct is incomplete.plasticity_retention_index is None


def test_barley_mass_and_optional_assay_blends():
    quality = _domain_assays_agriculture_grains.BarleyQualitySpec(D(10),D(12),D(98),protein_dry_basis=False)
    assert quality.protein_as_is_pct == 12
    assert quality.protein_db_pct == D(12)/D('.9')
    dry = replace(quality,protein_dry_basis=True,fine_extract_db_pct=D(80),plump_kernels_pct=D(90))
    assert dry.protein_db_pct == 12 and dry.protein_as_is_pct == D('10.8')
    assert dry.extractable_malt_solids_mass(u.Q_(D(100),'kg')).magnitude == 72
    with pytest.raises(ValueError): quality.extractable_malt_solids_mass(u.Q_(1,'kg'))
    blend = dry.blend_with(quality,self_mass_fraction=D('.5'))
    assert blend.fine_extract_db_pct is blend.plump_kernels_pct is None
    corn = _domain_assays_agriculture_grains.CornQualitySpec(moisture_pct=D(10),aflatoxin_ppb=D(10),test_weight_lb_per_bu=D(56))
    assert corn.blend_with(replace(corn,aflatoxin_ppb=None,test_weight_lb_per_bu=None),self_mass_fraction=D('.5')).aflatoxin_ppb is None
