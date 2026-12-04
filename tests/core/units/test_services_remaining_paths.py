"""Fallback audit evidence and boundary behavior of shared unit services."""
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from commodex.core.units import Q_, standards
from commodex.core.units import agricultural_specs as ag
from commodex.core.units import introspection as intro
from commodex.core.units import provenance as audit
from commodex.core.units.assays.agriculture.softs import SoftsAssay
from commodex.core.units.assays.base import MaterialSpec
from commodex.core.units.assays.metals.ores import BulkOreAssay
from commodex.core.units.composition import GasComposition, MaterialComposition
from commodex.core.units.exceptions import MissingReferenceConditionsError
from commodex.core.units.heat_content import HeatContentAssay
from commodex.core.units.reference_conditions import GasReferenceConditions
from commodex.core.units.registry import ureg
from commodex.core.units.temporal import (
    TemporalConversionSchedule,
    TimedConversionEntry,
)


def test_reference_catalog_preserves_usable_evidence_when_categories_or_records_fail(monkeypatch):
    unknown = SimpleNamespace(id='UninstalledAssay.reference')
    invalid = SimpleNamespace(id='SoftsAssay.invalid', constructor_arguments=lambda: ((), {}))
    valid = SimpleNamespace(id='SoftsAssay.valid', constructor_arguments=lambda: (('laboratory coffee', 'coffee'), {}))

    def records(category, **kwargs):
        if category == 'crude_oil':
            raise OSError('Reference category temporarily unavailable')
        return (unknown, invalid, valid) if category == 'agriculture' else ()

    audit._audit_reference_catalog_by_class.cache_clear()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(standards, 'reference_records', records)
            indexed = audit._audit_reference_catalog_by_class()
            assert tuple(indexed) == ('SoftsAssay',)
            assert len(indexed['SoftsAssay']) == 1
            assert indexed['SoftsAssay'][0][0].name == 'laboratory coffee'
            assert indexed['SoftsAssay'][0][1] is valid
    finally:
        audit._audit_reference_catalog_by_class.cache_clear()


def test_optional_calorific_measurements_are_audited_without_invented_counterparts():
    for kind in ('gcv', 'ncv'):
        heat = HeatContentAssay(**{kind: Q_(D(20), 'MJ/kg')})
        params = audit.inspect_assay_provenance(heat).reference_conditions.parameters
        assert params[kind] == Q_(D(20), 'MJ/kg')
        assert ({'gcv', 'ncv'} - {kind}).isdisjoint(params)
    ref = GasReferenceConditions.from_standard('iso15', compressibility_factor=D(1), water_mole_fraction=D(0))
    heat = HeatContentAssay.from_gas_composition(GasComposition({'CH4': D(1)}), dry_reference=ref, wet_reference=ref)
    # Audit partially restored records defensively if an optional state was lost.
    object.__setattr__(heat, 'dry_gas_state', None)
    result = audit.inspect_assay_provenance(heat)
    assert result.reference_conditions.compressibility_factor is None
    assert result.reference_conditions.classification == 'composition_dependent'


def test_composable_and_external_audit_metadata_do_not_require_dataclass_records():
    ore = BulkOreAssay(moisture_fraction=D('.2'))
    assert audit.inspect_assay_provenance(ore).reference_conditions.moisture_fraction == D('.2')
    material = MaterialSpec('composition only', composition=MaterialComposition({'Cu': D('.5')}, moisture_fraction=D('.1')))
    assert audit.inspect_assay_provenance(material).reference_conditions.moisture_fraction == D('.1')
    # A partially restored record may retain its composition before properties.
    object.__setattr__(material, 'properties', None)
    assert audit.inspect_assay_provenance(material).reference_conditions.moisture_fraction == D('.1')
    external = SimpleNamespace(commodity=42, actual_moisture_pct=D(5))
    info = audit.inspect_assay_provenance(external)
    assert info.commodity_id == 42
    assert info.reference_conditions.moisture_fraction == D('.05')


def test_audit_measured_catalog_evidence_is_distinct_from_indicative_benchmarks(monkeypatch):
    assay = SoftsAssay('certified laboratory coffee', 'coffee')
    record = SimpleNamespace(id='lab.coffee', version='lab-2025', value_kind='measured_value',
                             source={'citation': 'laboratory certificate'}, evidence_role='measurement',
                             uncertainty={'status': 'declared'})
    monkeypatch.setattr(audit, '_audit_reference_catalog_by_class', lambda: {'SoftsAssay': ((assay, record),)})
    result = audit.inspect_assay_provenance(assay)
    assert not result.estimated
    assert result.assay_id == 'lab.coffee'
    assert result.reference_conditions.parameters['reference_value_kind'] == 'measured_value'
    assert not any('Indicative' in warning for warning in result.warnings)


def test_agricultural_mode_audit_accepts_no_additional_numeric_parameters():
    assay = SoftsAssay.green_coffee_60kg_bag()
    result = ag._finalize_agricultural_mode(Q_(D(82), 'kg'), Q_(D(100), 'kg'), assay=assay, mode='roasting', return_metadata=True)
    assert result.quantity == Q_(D(82), 'kg')
    assert result.original_quantity == Q_(D(100), 'kg')


def test_gas_reference_pressure_requires_a_quantity_before_unit_access():
    with pytest.raises(TypeError, match='pressure quantity'):
        GasReferenceConditions(Q_(D(300), 'K'), 101325)


def test_linear_temporal_schedule_rejects_dates_outside_every_interpolation_gap():
    entries = [TimedConversionEntry('2025-01-01', '2025-01-02', 1),
               TimedConversionEntry('2025-01-10', '2025-01-11', 2),
               TimedConversionEntry('2025-01-20', '2025-01-21', 3)]
    schedule = TemporalConversionSchedule(entries, mode='linear')
    assert schedule.resolve(as_of='2025-01-15') == D('2.444444444444444444444444444')
    for when in ('2024-12-31', '2025-01-22'):
        with pytest.raises(MissingReferenceConditionsError, match='No temporal conversion entry'):
            schedule.resolve(as_of=when)


def test_introspection_plain_denominators_and_energy_roles():
    assert intro._physical_denominator(ureg.kg, ureg) == ureg.kg
    assert intro.discover_required_metadata('joule', 'MWh_th') == ()
    assert intro.discover_required_metadata('psia', 'bara') == ()
    assert intro.discover_required_metadata('meter', 'second') == ()


def test_conversion_failure_remediation_identifies_pressure_and_unavailable_heat():
    pressure = intro.explain_conversion('bar', 'psig', policy='strict')
    assert not pressure.convertible
    assert any('unqualified neutral pressure' in item for item in pressure.remediation)
    unavailable_heat = intro.explain_conversion('kg', 'MJ', assay=SimpleNamespace())
    assert not unavailable_heat.convertible
    assert any('heating value' in item for item in unavailable_heat.remediation)
    incompatible = intro.explain_conversion('meter', 'second')
    assert not incompatible.convertible
    assert any('dimensional compatibility' in item for item in incompatible.remediation)
