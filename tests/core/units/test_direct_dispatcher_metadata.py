"""Direct dispatchers preserve independent factors and auditable conversion paths."""
from decimal import Decimal as D
import pint
import pytest
from commodex.core.units import Q_, conversions as c
from commodex.core.units.assays.energy.petroleum import CrudeAssay
from commodex.core.units.assays.energy.natural_gas import GasAssay
from commodex.core.units.assays.energy.hydrogen import HydrogenAssay
from commodex.core.units.processing import EnergyStorageSpecification
from commodex.core.units.assays.environmental.certificate_units import EnvironmentalUnitSpecification
from tests.core.units._family_contracts import specimens


@pytest.mark.parametrize('assay',[x for x in specimens() if hasattr(x,'as_context')],ids=lambda x:type(x).__name__)
def test_legacy_dispatcher_routes_each_supported_assay_without_changing_identity_scaling(assay):
    if isinstance(assay,EnergyStorageSpecification): source,target='MWh','kWh'
    elif isinstance(assay,EnvironmentalUnitSpecification): source,target='dimensionless','dimensionless'
    else: source,target='kg','g'
    quantity=Q_(D(2),source)
    result=c.convert_commodity(quantity,target,assay=assay)
    assert result==quantity.to(target)


def test_raw_dispatcher_inputs_and_compatible_context_protocols():
    with pytest.raises(TypeError): c.convert_commodity(1,'g')
    assert c.convert_commodity(Q_(D(2),'kg'),'g').magnitude==2000
    gas=c.convert_commodity(Q_(D(1),'scf'),'MMBtu',btu_per_scf=1000)
    assert abs(gas.magnitude-D('.001')) < D('1e-20')
    class Empty:
        def as_context(self): return None
    assert c.convert_commodity(Q_(D(2),'kg'),'g',assay=Empty()).magnitude==2000
    class Measured:
        def __init__(self): self.basis=None
        def as_context(self,**kwargs):
            self.basis=kwargs['basis']
            context=pint.Context('measured density')
            context.add_transformation('[length] ** 3','[mass]',lambda registry,q: registry.Quantity(q.to('m^3').magnitude*D(900),'kg'))
            return context
    assay=Measured()
    assert c.convert_commodity(Q_(D(2),'m^3'),'kg',assay=assay,basis='declared').magnitude==1800
    assert assay.basis=='declared'
    result=c.convert_hydrocarbon(Q_(D(1),'oil_barrel'),'kg',api_gravity=35,return_metadata=True)
    expected=D('999.016')*D('141.5')/D('166.5')*D('.158987294928')
    assert float(result.quantity.magnitude)==pytest.approx(float(expected),rel=1e-13)
    assert result.original_quantity==Q_(D(1),'oil_barrel')


def test_legacy_dispatcher_rejects_models_without_its_context_protocol():
    for assay in specimens():
        if not hasattr(assay,'as_context'):
            with pytest.raises(TypeError): c.convert_commodity(Q_(D(1),'kg'),'g',assay=assay)


@pytest.mark.parametrize('source,target,rates,assay,expected,classification',[
    ('USD/kg','USD/g',None,None,D('.1'),'exact'),
    ('USD/kg','EUR/kg',{'EUR':D('.9')},None,D(90),'market_dependent'),
    ('USD/m^3','EUR/kg',{'EUR':D('.9')},CrudeAssay(density_kg_per_m3=800),D('.1125'),'assay_dependent'),
])
def test_direct_quote_metadata_captures_currency_and_physical_path(source,target,rates,assay,expected,classification):
    original=Q_(D(100),source)
    result=c.convert_commodity_quote(original,target,rates=rates,assay=assay,return_metadata=True)
    assert float(result.quantity.magnitude)==pytest.approx(float(expected),rel=1e-13)
    assert result.original_quantity==original
    assert result.method=='convert_commodity_quote'
    assert result.classification==classification
    assert result.conversion_path[0]==str(original.units)
    assert result.conversion_path[-1]==str(result.quantity.units)


@pytest.mark.parametrize('source,amount,target,commodity',[
    ('scf',D(1),'MMBtu','natural_gas'),('kg',D(1),'MJ','lng')])
def test_direct_gas_metadata_distinguishes_lng_mass_from_metered_gas_volume(source,amount,target,commodity):
    assay=GasAssay(gcv_btu_per_scf=1000,relative_density=.6)
    original=Q_(amount,source)
    result=c.convert_gas_energy(original,target,assay=assay,return_metadata=True)
    assert result.commodity_id==commodity
    assert result.classification=='composition_dependent'
    assert result.quantity==c.convert_gas_energy(original,target,assay=assay)
    assert 'gas_heating:gcv' in result.conversion_path


@pytest.mark.parametrize('basis',['gcv','ncv'])
def test_declared_gas_density_enables_mass_energy_roundtrip_and_notional_conservation(basis):
    assay=GasAssay(gcv_btu_per_scf=1000,ncv_btu_per_scf=900,relative_density=.6)
    original=Q_(D(10),'kg')
    expected=assay.lng_mass_to_energy(original,basis=basis).to('MJ')
    energy=c.convert_gas_energy(original,'MJ',assay=assay,basis=basis)
    assert energy==expected
    restored=c.convert_gas_energy(energy,'kg',assay=assay,basis=basis)
    assert float(restored.magnitude)==pytest.approx(10,rel=2e-13)
    quote=c.convert_commodity_quote(Q_(D(100),'USD/kg'),'USD/MJ',gas_assay=assay,gas_basis=basis)
    assert float(quote.magnitude*energy.magnitude)==pytest.approx(1000,rel=2e-13)
    with pytest.raises(pint.DimensionalityError):
        c.convert_gas_energy(original,'MJ',assay=GasAssay(gcv_btu_per_scf=1000),basis=basis)


@pytest.mark.parametrize('mode,source,amount,target,expected',[
    ('carrier_to_h2','kg',D(10),'kg',D('1.6')),
    ('h2_to_carrier','kg',D('1.6'),'kg',D(10)),
    ('h2_to_nm3','kg',D(1),'Nm3_H2',D(1)/D(str(c.H2_DENSITY_0C_KG_NM3))),
    ('nm3_to_h2','Nm3_H2',D(10),'kg',D(10)*D(str(c.H2_DENSITY_0C_KG_NM3))),
])
@pytest.mark.parametrize('metadata',[False,True])
def test_explicit_hydrogen_carrier_and_reference_volume_modes(mode,source,amount,target,expected,metadata):
    assay=HydrogenAssay('declared carrier','carrier',800,h2_mass_fraction=.2,default_cracking_efficiency=.8)
    result=c.convert_hydrogen(Q_(amount,source),target,assay=assay,mode=mode,return_metadata=metadata)
    quantity=result.quantity if metadata else result
    assert float(quantity.magnitude)==pytest.approx(float(expected),rel=2e-13)
    if metadata:
        assert result.method=='convert_hydrogen:'+mode
        assert mode in result.conversion_path
        assert result.classification==('estimated_or_measured_yield' if 'carrier' in mode else 'composition_dependent')
