"""Independent rounding, representation and context-isolation boundaries."""
import commodex.core.units.precision as _domain_precision
from decimal import Decimal as D, getcontext
import pytest
import commodex.core.units as u
from commodex.core.units import precision as p


@pytest.mark.parametrize('digits', [True, 0, -1, 1.5, '28', None])
def test_precision_context_rejects_invalid_digits(digits):
    with pytest.raises(ValueError):
        with _domain_precision.decimal_precision(digits):
            pytest.fail('invalid context entered')


def test_precision_context_restores_after_failure():
    before = getcontext().copy()
    with pytest.raises(RuntimeError):
        with _domain_precision.decimal_precision(50):
            assert (D('1e30') + 1) - D('1e30') == 1
            raise RuntimeError('aborted calculation')
    assert getcontext().prec == before.prec
    assert getcontext().rounding == before.rounding


@pytest.mark.parametrize('value', [True, None, [], complex(1, 2)])
def test_decimal_padding_rejects_non_real_inputs(value):
    with pytest.raises(TypeError): _domain_precision.pad_ieee754_decimal(value)


@pytest.mark.parametrize('digits', [True, 0, -1, 2.5, '17'])
def test_decimal_padding_rejects_invalid_significant_digits(digits):
    with pytest.raises(ValueError): _domain_precision.pad_ieee754_decimal(1, sig_digits=digits)


@pytest.mark.parametrize('value', [float('nan'), float('inf'), -float('inf'), D('NaN'), D('sNaN'), D('Infinity'), 'NaN', '-Infinity'])
def test_decimal_padding_rejects_nonfinite_values(value):
    with pytest.raises(ValueError): _domain_precision.pad_ieee754_decimal(value)


@pytest.mark.parametrize('value,expected', [(1.25, '1.2500'), (' 1.25 ', '1.2500'), (123, '123.00'), (D('-0'), '-0.0000'), (0, '0.0000')])
def test_padding_preserves_value_sign_and_significant_digits(value, expected):
    actual = _domain_precision.pad_ieee754_decimal(value, sig_digits=5)
    assert actual.as_tuple() == D(expected).as_tuple()


@pytest.mark.parametrize('value', [D('123456789012345678901'), D('1e20'), D('1e30'), D('1.2345678901234567890123456789')])
def test_padding_never_rounds_existing_significant_digits(value):
    actual = _domain_precision.pad_ieee754_decimal(value)
    assert actual == value
    assert len(actual.as_tuple().digits) >= 17


@pytest.mark.parametrize('value', [True, None, '1.2', complex(1, 2)])
def test_binary64_conversion_rejects_non_real_inputs(value):
    with pytest.raises(TypeError): _domain_precision.to_ieee754_float(value)


@pytest.mark.parametrize('value', [D('1e999'), D('Infinity'), float('nan'), -float('inf')])
def test_binary64_conversion_rejects_nonfinite_and_overflow(value):
    with pytest.raises(ValueError): _domain_precision.to_ieee754_float(value)


def test_scalar_policy_uses_decimal_when_any_reference_requires_it():
    value = D('0.125')
    assert _domain_precision.preserve_ieee754_scalar(value) == .125
    assert isinstance(_domain_precision.preserve_ieee754_scalar(value, 1, u.Q_(1., 'kg')), float)
    for references in ((1, D(1)), (u.Q_(D(1), 'kg'), 1)):
        result = _domain_precision.preserve_ieee754_scalar(value, *references)
        assert isinstance(result, D) and result == value
        assert len(result.as_tuple().digits) >= 17


def test_quantity_padding_preserves_identity_when_no_change_is_needed():
    precise = u.Q_(D('1.2345678901234567'), 'kg')
    assert _domain_precision.ensure_quantity_ieee754(precise) is precise
    short = u.Q_(D('1.25'), 'kg')
    padded = _domain_precision.ensure_quantity_ieee754(short)
    assert padded == short and padded is not short
    assert padded.units == u.ureg.kg
    assert short.magnitude.as_tuple() == D('1.25').as_tuple()
    assert len(padded.magnitude.as_tuple().digits) == 17
    for value in (1, 1.25):
        result = _domain_precision.ensure_quantity_ieee754(u.Q_(value, 'kg'))
        assert isinstance(result.magnitude, float) and result.magnitude == value
    complex_quantity = u.Q_(complex(1, 2), 'kg')
    assert _domain_precision.ensure_quantity_ieee754(complex_quantity) is complex_quantity


def test_formatting_switches_between_fixed_and_scientific_without_value_loss():
    assert _domain_precision.format_ieee754(u.Q_(D('1.25'), 'kg'), sig_digits=5) == '1.2500 kilogram'
    for value in (D('1e-13'), D('1e30')):
        rendered = _domain_precision.format_ieee754(value)
        assert 'E' in rendered and D(rendered) == value
    assert 'E' not in _domain_precision.format_ieee754(D('1e-12'))
    assert _domain_precision.format_ieee754(D('-0'), sig_digits=3) == '-0.00'


def test_unknown_precision_interface_is_not_silently_resolved():
    with pytest.raises(AttributeError): getattr(p, 'missing_precision_policy')
