"""Every family converter validates its assay and preserves ordinary unit scaling."""
import commodex.core.units.processing as _domain_processing
import commodex.core.units.assays.environmental.certificate_units as _domain_assays_environmental_certificate_units
from decimal import Decimal as D
import inspect
import re
import pytest
import commodex.core.units as u
from tests.core.units._family_contracts import specimens


def cases():
    values = []
    special = {'CrudeAssay':'hydrocarbon','GasAssay':'gas_energy','NGLAssay':'ngl'}
    for assay in specimens():
        cls_name = type(assay).__name__
        stem = special.get(cls_name,re.sub(r'(?<!^)(?=[A-Z])','_',cls_name.removesuffix('Assay').removesuffix('Specification')).lower())
        function = getattr(u,'convert_'+stem,None)
        if callable(function): values.append(pytest.param(assay,function,id=cls_name))
    return values


@pytest.mark.parametrize('assay,converter',cases())
def test_family_converters_preserve_identity_scaling_and_validate_protocols(assay,converter):
    if isinstance(assay,_domain_processing.EnergyStorageSpecification): source,target,factor = 'MWh','kWh',1000
    elif isinstance(assay,_domain_assays_environmental_certificate_units.EnvironmentalUnitSpecification): source,target,factor = 'dimensionless','dimensionless',1
    else: source,target,factor = 'kg','g',1000
    quantity = u.Q_(D(2),source)
    output = converter(quantity,target,assay=assay)
    assert output.magnitude == 2*factor
    result = converter(quantity,target,assay=assay,return_metadata=True)
    assert result.quantity == output
    with pytest.raises(TypeError): converter(1,target,assay=assay)
    with pytest.raises(TypeError): converter(quantity,target,assay=object())
    if 'mode' in inspect.signature(converter).parameters:
        with pytest.raises(u.UnsupportedConversionError): converter(quantity,target,assay=assay,mode='unknown')
