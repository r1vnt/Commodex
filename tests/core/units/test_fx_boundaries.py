"""Dated FX and settlement boundaries with independent monetary arithmetic."""
import commodex.core.units.currencies as _domain_currencies
import commodex.core.units.conversions as _domain_conversions
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from hashlib import sha256
import json
import shutil
import pytest
import commodex.core.units as u
from commodex.core.units import currencies as c, conversions as conv

NOW = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)


def test_canonical_currency_code_remains_valid_in_an_unconfigured_vendor_namespace():
    record = next(record for record in _domain_currencies.CURRENCY_CATALOG.records if record.code == 'USD' and record.status == 'current')
    catalogue = _domain_currencies.CurrencyCatalog([record],version='test',observed_on='2026-11-25')
    assert catalogue.resolve('USD',vendor='unconfigured-feed') is record


def fixing(**changes):
    values = dict(base='USD', quote='EUR', rate=D('.8'), source='reviewed test fixing', timestamp=NOW, tenor='spot', methodology='mid')
    values.update(changes)
    return _domain_currencies.FXFixing(**values)


@pytest.mark.parametrize('changes', [{'code': 'usd'}, {'status': 'unknown'}, {'minor_digits': True}, {'minor_digits': -1}, {'valid_from': '2026-01-01', 'valid_to': '2026-01-01'}, {'valid_from': NOW}])
def test_currency_records_reject_invalid_identifiers_precision_and_validity(changes):
    with pytest.raises((ValueError, TypeError)): replace(_domain_currencies.CURRENCY_CATALOG.resolve('USD'), **changes)


@pytest.mark.parametrize('changes', [{'alias': ''}, {'scale': 0}, {'scale': -1}, {'valid_from': '2026-01-02', 'valid_to': '2026-01-01'}])
def test_vendor_aliases_require_nonempty_names_positive_scale_and_ordered_dates(changes):
    values = dict(alias='vendorDollar', code='USD', unit='USD')
    values.update(changes)
    with pytest.raises(ValueError): _domain_currencies.CurrencyAlias(**values)


def test_alias_catalogues_reject_unknown_currency_and_conflicting_source_rules():
    usd = _domain_currencies.CURRENCY_CATALOG.resolve('USD')
    with pytest.raises(ValueError):
        _domain_currencies.CurrencyCatalog((usd,), version='test', observed_on='2026-11-25', aliases=(_domain_currencies.CurrencyAlias('x', 'EUR', 'EUR'),))
    alias = _domain_currencies.CurrencyAlias('dollar', 'USD', 'USD', vendor='feed')
    catalog = _domain_currencies.CurrencyCatalog((usd,), version='test', observed_on='2026-11-25', aliases=(alias, alias))
    with pytest.raises(u.AmbiguousUnitError): catalog.resolve_alias('dollar', vendor='feed')
    with pytest.raises(ValueError): catalog.resolve('missing', vendor='other')


@pytest.mark.parametrize('identifier', [None, '', ' '])
def test_empty_currency_identifiers_are_not_guessed(identifier):
    with pytest.raises(ValueError): _domain_currencies.parse_currency(identifier)


def test_historical_currency_requires_a_date_and_unknown_end_dates_fail_closed():
    with pytest.raises(u.MissingReferenceConditionsError): _domain_currencies.parse_currency('FRF')
    assert _domain_currencies.parse_currency('USD').code == 'USD'
    assert _domain_currencies.parse_currency('USD', as_of='2026-11-25').code == 'USD'
    old = replace(_domain_currencies.CURRENCY_CATALOG.resolve('USD'), status='historical', valid_from=date(2000, 1, 1), valid_to=None)
    catalog = _domain_currencies.CurrencyCatalog((old,), version='test', observed_on='2026-11-25')
    with pytest.raises(ValueError, match='Insufficient exact validity'): catalog.resolve('USD', as_of='2020-01-01')


def test_snapshot_schema_is_checked_even_when_payload_checksum_matches(tmp_path):
    directory = tmp_path/'currencies'
    shutil.copytree(_domain_currencies.DATA_DIRECTORY, directory)
    path = directory/'reference.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['schema_version'] = 999
    path.write_text(json.dumps(data), encoding='utf-8')
    manifest_path = directory/'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['derived_sha256']['reference.json'] = sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(ValueError, match='Unsupported/mismatched'): _domain_currencies.load_currency_catalog(directory)


def test_settlement_and_redenomination_require_quantity_and_valid_contract_dates():
    with pytest.raises(TypeError): _domain_currencies.round_currency(D(1))
    with pytest.raises(TypeError): _domain_currencies.redenominate_currency(D(1), 'missing', as_of='2026-11-25')
    with pytest.raises(ValueError, match='Unknown redenomination'):
        _domain_currencies.redenominate_currency(u.Q_(D(1), 'USD'), 'missing', as_of='2026-11-25')
    with pytest.raises(ValueError): _domain_currencies.CurrencySettlementRule('USD', D('.01'), valid_from='2026-01-01', valid_to='2026-01-01')


@pytest.mark.parametrize('expiry', ['tomorrow', NOW.replace(tzinfo=None), NOW-timedelta(seconds=1)])
def test_fixings_reject_invalid_or_backward_expiries(expiry):
    with pytest.raises(ValueError): fixing(valid_until=expiry)


def test_fixing_sets_require_valid_time_and_age_and_expose_mapping_length():
    with pytest.raises(ValueError): _domain_currencies.FXRateSet((fixing(),), as_of=NOW.replace(tzinfo=None))
    with pytest.raises(ValueError): _domain_currencies.FXRateSet((fixing(),), as_of=NOW, max_age=timedelta(seconds=-1))
    rates = _domain_currencies.FXRateSet((fixing(),), as_of=NOW)
    assert len(rates) == 1 and dict(rates) == {'USD/EUR': D('.8')}


@pytest.mark.parametrize('base', ['USD/kg', 'kg', 'USD_cent'])
def test_fx_anchors_require_isolated_major_currency(base):
    with pytest.raises(ValueError): _domain_conversions.create_fx_context({'EUR': D('.8')}, base_currency=base)


@pytest.mark.parametrize('rate', [0, -1, float('inf'), D('NaN')])
def test_nonpositive_and_nonfinite_rates_are_rejected_in_both_fx_apis(rate):
    with pytest.raises(ValueError): _domain_conversions.create_fx_context({'EUR': rate})
    with pytest.raises(ValueError): _domain_conversions.convert_currency(u.Q_(D(1), 'USD'), 'EUR', rates={'EUR': rate})


@pytest.mark.parametrize('target', ['USD/kg', 'kg', 'USD**2'])
def test_conversion_rejects_non_currency_targets(target):
    with pytest.raises(ValueError): _domain_conversions.convert_currency(u.Q_(D(1), 'USD'), target, rates={})


def test_missing_fx_anchors_and_non_quantity_inputs_fail_explicitly():
    with pytest.raises(TypeError): _domain_conversions.convert_currency(1, 'USD', rates={})
    with pytest.raises(u.MissingFXRateError): _domain_conversions.convert_currency(u.Q_(D(1), 'EUR'), 'USD', rates={})
    with pytest.raises(u.MissingFXRateError): _domain_conversions.convert_currency(u.Q_(D(1), 'USD'), 'EUR', rates={})
    with pytest.raises(ValueError): _domain_conversions._replace_numerator_currency(u.Q_(D(1), 'USD**2'), 'USD', u.ureg.EUR, D('.8'))
    with pytest.raises(ValueError): _domain_conversions._quantize_currency_settlement(u.Q_(D('NaN'), 'USD'), u.ureg.USD)


def test_decimal_cross_rates_and_minor_settlement_conserve_unrounded_notional():
    rates = {'USD': D(1), 'EUR': D('.8'), 'GBP': D('.6')}
    price = u.Q_(D('-125.125'), 'USD/kg')
    converted = _domain_conversions.convert_currency(price, 'GBP', rates=rates)
    assert converted.magnitude == D('-75.075')
    assert _domain_conversions.convert_currency(converted, 'USD', rates=rates) == price
    rounded = _domain_conversions.convert_currency(u.Q_(D('1.005'), 'USD'), 'USD', rates=rates, quantize_settlement=True)
    assert rounded.magnitude == D('1.00')
