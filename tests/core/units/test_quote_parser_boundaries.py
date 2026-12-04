"""Malformed conventions and compound quotation grammar boundaries."""
import commodex.core.units.quote_parser as _domain_quote_parser
import pytest
import pint
import commodex.core.units as u
from commodex.core.units.quote_parser import QuoteTokenRule as QuoteTokenRule
from commodex.core.units.quote_parser import QuoteParsingContext as QuoteParsingContext


@pytest.mark.parametrize('token', [None, '', 'not one token', '12bad'])
def test_quote_rules_require_whole_tokens(token):
    with pytest.raises(ValueError): QuoteTokenRule(token, 'kg')


def test_quote_rules_and_context_require_explicit_valid_metadata():
    with pytest.raises(ValueError): QuoteTokenRule('bu', None)
    with pytest.raises(TypeError): QuoteParsingContext(currency_catalog=object())
    with pytest.raises(TypeError): u.parse_unit('USD/kg', context=object())


@pytest.mark.parametrize('power', ['-2', '+2'])
def test_explicit_signed_integer_powers_in_compound_denominators(power):
    actual = _domain_quote_parser.parse_quote_unit('USD/(kg**'+power+')')
    assert actual == u.ureg.USD / (u.ureg.kg ** int(power))


@pytest.mark.parametrize('rule_unit', ['dimensionless', 'USD/EUR', 'kg', 'USD**2'])
def test_source_rules_cannot_make_non_currency_numerators_valid(rule_unit):
    context = QuoteParsingContext(token_rules=(QuoteTokenRule('vendorPrice', rule_unit),))
    with pytest.raises(ValueError, match='isolated currency'):
        _domain_quote_parser.parse_quote_unit('vendorPrice/kg', context=context)


def test_unknown_legacy_numerator_is_rejected_without_guessed_currency():
    with pytest.raises((ValueError, pint.PintError)):
        _domain_quote_parser.parse_quote_unit('missing_currency/kg', context=QuoteParsingContext(strict=False))


def test_explicit_default_currency_is_applied_to_an_unqualified_context():
    result = u.parse_unit('EUR/kg', default_currency='EUR', context=QuoteParsingContext())
    assert result == u.ureg.EUR / u.ureg.kg


@pytest.mark.parametrize('raw', [None, '', ' ', 'USD'])
def test_quote_normalizer_rejects_empty_or_incomplete_internal_expressions(raw):
    from commodex.core.units.quote_parser import _quote_parsing_normalize_quote_expression
    with pytest.raises(ValueError):
        _quote_parsing_normalize_quote_expression(raw, QuoteParsingContext())
