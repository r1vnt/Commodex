"""Audit every supported assay family and uncertainty assembly route."""
from dataclasses import dataclass, replace
from decimal import Decimal as D
import json
import pytest
import commodex.core.units as u
from commodex.core.units import provenance as p
from tests.core.units._family_contracts import specimens


@pytest.mark.parametrize('assay', specimens(), ids=lambda a: type(a).__name__)
def test_each_assay_provenance_is_complete_reproducible_and_json_safe(assay):
    info = p.inspect_assay_provenance(assay)
    assert info.assay_id and info.assay_version
    assert '+sha256:' in info.assay_version
    assert len(p.compute_assay_fingerprint(assay)) == 64
    assert p.compute_assay_fingerprint(assay) == p.compute_assay_fingerprint(assay)
    assert info.reference_conditions.classification in {item.value for item in p.ConversionClassification}
    result = p.build_conversion_result(u.Q_(D(1000), 'g'),u.Q_(D(1),'kg'),assay=assay)
    restored = json.loads(json.dumps(result.to_dict()))
    assert restored['assay_id'] == info.assay_id
    assert restored['assay_version'] == info.assay_version
    assert restored['quantity']['unit'] == 'gram'
    assert D(restored['quantity']['magnitude']) == 1000


@dataclass(frozen=True)
class CustomAssay:
    version: str = 'lab-1'
    moisture_fraction: D = D('.1')
    reference_temperature: object = None
    reference_pressure: object = None


def test_custom_version_and_reference_state_are_preserved():
    assay = CustomAssay(reference_temperature=u.Q_(300,'K'),reference_pressure=u.Q_(100,'kPa'))
    info = p.inspect_assay_provenance(assay, extra_parameters={'method':'test lab'}, classification_override=p.ConversionClassification.STATE_AND_MODEL_DEPENDENT)
    assert info.assay_id == 'CustomAssay'
    assert info.assay_version.startswith('lab-1+sha256:')
    ref = info.reference_conditions
    assert ref.temperature == u.Q_(300,'K') and ref.pressure == u.Q_(100,'kPa')
    assert ref.moisture_fraction == D('.1')
    assert ref.parameters['method'] == 'test lab'
    assert p.compute_assay_fingerprint(assay) != p.compute_assay_fingerprint(replace(assay,version='lab-2'))
    for value in (True, '1', D('NaN'), float('inf')):
        with pytest.raises((TypeError,ValueError)): p._audit_dec(value)
    reference = u.ReferenceConditions(parameters={'nested':{'values':[u.Q_(1,'kg')]},'scalar':2.5})
    assert reference.parameters['nested']['values'][0] == u.Q_(1,'kg')
    assert p._audit_serialize_audit_value(frozenset({'N2','CH4'})) == ['CH4','N2']
    assert p._audit_serialize_audit_value(set()) == []
    assert p._audit_serialize_audit_value(test_custom_version_and_reference_state_are_preserved) == {
        'callable': __name__ + '.test_custom_version_and_reference_state_are_preserved'}


@pytest.mark.parametrize('uncertainty,expected', [
    (None,D(0)), (D('.1'),D(100)), (u.Q_(D(100),'g'),D(100)),
    ({'input':u.Q_(D(100),'g')},D(100)), ({'relative':D('.2')},D(200)),
    ({'quantity':D('.3'),'relative':D('.4')},D(500)),
])
def test_result_uncertainty_uses_unrounded_linear_sensitivity(uncertainty,expected):
    result = p.build_conversion_result(u.Q_(D(1000),'g'),u.Q_(D(1),'kg'),uncertainties=uncertainty)
    assert result.uncertainty == expected
    assert result.uncertainty_quantity == u.Q_(expected,'g')
    assert result.relative_uncertainty == expected/1000
    assert result.classification == 'exact' and not result.estimated


def test_zero_input_nonlinear_parameter_uncertainty_and_explicit_metadata():
    def evaluator(values): return values['quantity']*2 + values['offset']
    result = p.build_conversion_result(u.Q_(D(3),'kg'),u.Q_(D(0),'kg'),
        parameter_evaluator=evaluator,base_parameters={'quantity':D(0),'offset':D(3)},uncertainties=D('.5'),
        commodity_id='custom',conversion_path=('a','b'),method='calibrated',standard='lab',standard_version='1',
        estimated=True,warnings=('domain approximation',))
    assert result.uncertainty == 1 and result.estimated
    assert result.conversion_path == ('a','b') and result.standard == 'lab' and result.standard_version == '1'
    assert result.warnings == ('domain approximation',)
    parameter = p.build_conversion_result(u.Q_(D(3),'kg'),u.Q_(D(0),'kg'),
        parameter_evaluator=evaluator,base_parameters={'quantity':D(0),'offset':D(3)},
        uncertainties={'offset':u.Q_(D('.5'),'kg')})
    assert parameter.uncertainty == D('.5')
    zero = p.build_conversion_result(u.Q_(0,'kg'),u.Q_(0,'kg'),uncertainties=D('.1'))
    assert zero.uncertainty == 0 and zero.relative_uncertainty is None
    no_uncertainty = p.build_conversion_result(u.Q_(1,'kg'),u.Q_(1,'kg'),classification='assay_dependent')
    assert no_uncertainty.uncertainty_quantity is no_uncertainty.relative_uncertainty is None
    explicit = u.ReferenceConditions(classification='market_dependent')
    assert p.build_conversion_result(u.Q_(1,'kg'),u.Q_(1,'kg'),reference_conditions=explicit).classification == 'market_dependent'


@pytest.mark.parametrize('uncertainty,error', [(-1,ValueError),({'quantity':-1},ValueError),({'relative':-1},ValueError),
    ({'unknown':1},ValueError),(True,TypeError),('1',TypeError)])
def test_invalid_uncertainty_specifications_do_not_create_audit_results(uncertainty,error):
    with pytest.raises(error):
        p.build_conversion_result(u.Q_(1,'kg'),u.Q_(1,'kg'),uncertainties=uncertainty)


def test_conversion_result_validation_and_fallback_classification():
    original = p.build_conversion_result(u.Q_(1,'kg'),u.Q_(1,'kg'))
    for changes in ({'quantity':1}, {'original_quantity':1}):
        with pytest.raises(TypeError): replace(original,**changes)
    with pytest.raises(ValueError): replace(original,uncertainty=-1)
    assert replace(original,reference_conditions=None).classification == 'exact'
    with pytest.raises(TypeError): u.ReferenceConditions(temperature=300)
