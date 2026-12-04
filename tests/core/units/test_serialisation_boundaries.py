"""Payload metadata, numeric overflow and renderer boundary contracts."""
import commodex.core.units.registry as _domain_registry
from decimal import Decimal as D
import pytest
import commodex.core.units as u


@pytest.mark.parametrize('payload', [None,{}, {'m':'1'}, {'u':'kg'}, {'m':True,'u':'kg'},
    {'m':[],'u':'kg'}, {'m':'1','u':''}, {'m':'1','u':1}, {'m':'NaN','u':'kg'},
    {'m':'Infinity','u':'kg'}, {'m':'invalid','u':'kg'}, {'m':'1','u':'missing_unit'},
    {'m':'1','u':'kg','schema_version':True}, {'m':'1','u':'kg','registry_version':1},
    {'m':'1','u':'kg','definition_hash':1},
])
def test_quantity_payload_rejects_malformed_fields_and_types(payload):
    with pytest.raises(ValueError): _domain_registry.quantity_from_dict(payload)


@pytest.mark.parametrize('field,expectation', [('schema_version',2),('registry_version','different'),('definition_hash','different')])
def test_payload_and_requested_registry_metadata_cannot_conflict(field,expectation):
    payload = _domain_registry.quantity_to_dict(u.Q_(D('1.23456789'),'kg'),include_metadata=True)
    with pytest.raises(u.RegistryCompatibilityError):
        _domain_registry.quantity_from_dict(payload,**{'expected_'+field:expectation})


def test_decimal_deserialization_does_not_hide_float_overflow():
    payload = {'m':'1e1000','u':'kg'}
    assert _domain_registry.quantity_from_dict(payload).magnitude == D('1e1000')
    with pytest.raises(ValueError,match='overflows'): _domain_registry.quantity_from_dict(payload,as_decimal=False)
    with pytest.raises(TypeError): _domain_registry.quantity_to_dict(1)
    with pytest.raises(TypeError): _domain_registry.quantity_to_dict(u.Q_(True,'kg'))
    with pytest.raises(ValueError): _domain_registry.quantity_to_dict(u.Q_(float('nan'),'kg'))


@pytest.mark.parametrize('quote', [1,'kg','kg/m','USD**2/kg','USD/EUR','USD/percent','USD/USD/kg'])
def test_quote_decomposition_rejects_nonisolated_currency_or_nonphysical_denominator(quote):
    with pytest.raises((TypeError,ValueError)): _domain_registry.decompose_quote(quote)


def test_formatting_preserves_structural_unit_powers_and_scientific_notation():
    assert u.format_quantity(u.Q_(D('1e20'),'kg'),style='latex') == r'1\times 10^{20}\,\mathrm{kilogram}'
    assert u.format_quantity(u.Q_(2,''),style='latex') == '2'
    square = u.format_quantity(u.Q_(2,'meter**2/second**2'),style='latex')
    assert r'\mathrm{meter}^{2}' in square and r'\mathrm{second}^{2}' in square
    for precision in (-1,True,1.5):
        with pytest.raises(ValueError): u.format_quantity(u.Q_(1,'kg'),precision=precision)
    with pytest.raises(TypeError): u.format_quantity(1)
    with pytest.raises(ValueError): u.format_quantity(u.Q_(1,'kg'),style='unsupported')
    assert u.format_quantity(u.Q_(D('1.2300'),'kg'),style='canonical') == '1.2300 kilogram'


def test_batch_parsing_requires_paired_lengths_and_unit_shapes():
    with pytest.raises(TypeError): _domain_registry.parse_quantities([1],units=object())
    with pytest.raises(ValueError): _domain_registry.parse_quantities([1,2],units=['kg'])
    assert _domain_registry.parse_quantities([],units=[]) == []
    assert _domain_registry.parse_quantities(['1','2'],units=['kg','kg']) == [u.Q_(D(1),'kg'),u.Q_(D(2),'kg')]


@pytest.mark.parametrize('classification',[_domain_registry.is_currency,_domain_registry.is_commodity_price,_domain_registry.is_flow_rate])
def test_classifiers_do_not_infer_dimensions_from_arbitrary_python_objects(classification):
    assert not classification('USD/kg')
