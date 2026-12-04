"""Catalogue edge contracts and uncertainty cancellation safeguards."""
from decimal import Decimal as D
import pytest
from commodex.core.units import standards as s, uncertainty as un


def test_catalogue_iteration_and_standard_category_validation():
    records=s.reference_records('natural_gas')
    assert records and len({record.id for record in records}) == len(records)
    assert all(s.reference_record('natural_gas',record.id) == record for record in records)
    assert s.recommended_standards()
    with pytest.raises(ValueError,match='category'):
        s.recommended_standards('unknown')


def test_psd_rejects_negative_diagonal_even_without_any_covariance_edges():
    with pytest.raises(ValueError,match='positive semi-definite'):
        un._validate_correlation_psd([[D(-1)]])


def test_measured_zero_correlation_and_nonzero_correlation_both_propagate():
    independent=un.propagate_uncertainty({'x':2,'y':3},{'x':1,'y':2},correlations={('x','y'):0})
    correlated=un.propagate_uncertainty({'x':2,'y':3},{'x':1,'y':2},correlations={('x','y'):D('.5')})
    assert independent.variance == 40
    assert correlated.variance == 52


def test_singular_covariance_tiny_rounding_cancellation_is_clamped():
    # The supplied matrix differs from exact singularity by less than LDL tolerance.
    result=un.propagate_uncertainty({'x':1,'y':-1},{'x':1,'y':1},
                                   covariance={('x','y'):D('1.0000000000000000000000001')})
    assert result.variance == 0
    assert result.standard_uncertainty == 0


def test_negative_variance_remains_a_second_defence_if_psd_validator_regresses(monkeypatch):
    # Fault injection isolates the final variance guard from the earlier matrix guard.
    monkeypatch.setattr(un,'_validate_correlation_psd',lambda matrix: None)
    with pytest.raises(ValueError,match='propagated variance'):
        un.propagate_uncertainty({'a':1,'b':1,'c':1},{'a':1,'b':1,'c':1},
                                 correlations=[[1,D('-.75'),D('-.75')],
                                               [D('-.75'),1,D('-.75')],
                                               [D('-.75'),D('-.75'),1]])


def test_callable_uncertainty_accepts_a_scalar_result():
    result=un.propagate_callable_uncertainty(lambda p: 2*p['x']+3,{'x':D(4)},{'x':D('.25')})
    assert result.value == 11
    assert result.standard_uncertainty == D('.5')


def test_optional_uncertainty_success_preserves_measurement_and_tag():
    pytest.importorskip('uncertainties')
    measured=un.uncertain_quantity(10,.25,'kg',tag='scale certificate')
    assert measured.magnitude.nominal_value == 10
    assert measured.magnitude.std_dev == .25
    assert measured.magnitude.tag == 'scale certificate'
