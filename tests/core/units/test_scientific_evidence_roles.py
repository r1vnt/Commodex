"""Published indicative assays, cargo observations and contract specifications stay distinct."""
from dataclasses import replace
from types import MappingProxyType
from decimal import Decimal as D
import hashlib
import pytest
from commodex.core.units import Q_,CrudeAssay
from commodex.core.units import standards as s,provenance as p,registry as r


@pytest.mark.parametrize('factory,api,sulfur',[('brent',38.3,.4),('wti',40.8,.24),('dubai',31.,2.13),('arab_light',33.4,1.77)])
def test_original_indicative_crude_presets_are_preserved_and_not_promoted_to_measurements(factory,api,sulfur):
    assay=getattr(CrudeAssay,factory)()
    assert assay.api_gravity==pytest.approx(api)
    assert assay.sulfur_percentage==sulfur
    info=p.inspect_assay_provenance(assay)
    assert info.reference_conditions.parameters['reference_value_kind']=='indicative_benchmark'
    assert info.reference_conditions.parameters['reference_uncertainty_status']=='unknown'
    assert info.reference_conditions.parameters['standards_compliance_verified'] is False
    assert any('not a cargo measurement or contractual specification' in warning for warning in info.warnings)
    assert info.estimated


def test_primary_producer_sample_is_dated_sourced_and_still_indicative():
    record=s.reference_record('crude_oil','CrudeAssay.bp_forties_20220308')
    assay=CrudeAssay.bp_forties_20220308()
    assert assay.api_gravity==pytest.approx(42.1)
    assert assay.sulfur_percentage==.56 and assay.tan==.10
    assert record.source['publisher']=='BP' and record.source['sample_date']=='2022-03-08'
    assert record.source['url'].startswith('https://www.bp.com/')
    assert record.evidence_role=='producer_published_indicative_assay'
    assert record.value_kind=='indicative_benchmark' and record.uncertainty['status']=='unknown'
    assert p.inspect_assay_provenance(assay).reference_conditions.parameters['reference_evidence_role']==record.evidence_role
    with pytest.raises(KeyError):
        s.reference_record('crude_oil',record.id,version='2026-11-27')
    manifest=s.REFERENCE_DIRECTORY/'standards'/s.REFERENCE_VERSION/'manifest.json'
    assert r.REFERENCE_DATA_HASHES['assay_reference_manifest']==hashlib.sha256(manifest.read_bytes()).hexdigest()


@pytest.mark.parametrize('kind,role',[('measured_value','cargo_measurement'),('contractual_specification','contractual_specification')])
def test_explicit_observation_and_contract_evidence_is_not_classified_as_an_indicative_preset(kind,role,monkeypatch):
    assay=CrudeAssay(name='identified cargo or contract',api_gravity=35)
    record=replace(s.reference_record('crude_oil','CrudeAssay.brent'),id='CrudeAssay.independent_evidence',value_kind=kind,
        source=MappingProxyType({'citation':'Identified external source record','evidence_role':role}),
        uncertainty=MappingProxyType({'status':'reported' if kind=='measured_value' else 'not_applicable'}))
    monkeypatch.setattr(p,'_audit_reference_catalog_by_class',lambda:{'CrudeAssay':((assay,record),)})
    info=p.inspect_assay_provenance(assay)
    assert info.reference_conditions.parameters['reference_value_kind']==kind
    assert info.reference_conditions.parameters['reference_evidence_role']==role
    assert not any('Indicative reference assay' in warning for warning in info.warnings)
    assert info.estimated is (kind!='measured_value')


def test_user_descriptive_metadata_cannot_upgrade_unverified_scientific_claims():
    assay=CrudeAssay.brent()
    result=p.build_conversion_result(Q_(D(1000),'kg'),Q_(D(1),'metric_ton'),assay=assay,
        extra_parameters={'standards_compliance_verified':True,'reference_value_kind':'measured_value'})
    assert result.reference_conditions.parameters['standards_compliance_verified'] is False
    assert result.reference_conditions.parameters['reference_value_kind']=='indicative_benchmark'
    standalone=p.build_conversion_result(Q_(D(1000),'g'),Q_(D(1),'kg'),standard='Referenced external standard',
        extra_parameters={'standards_compliance_verified':True})
    assert standalone.reference_conditions.parameters['standards_compliance_verified'] is False


def test_verification_priorities_record_scope_without_claiming_compliance():
    records=s.recommended_standards()
    priority=[record for record in records if record.get('verification_priority')]
    assert len(priority)==10
    assert all(record['compliance_verified'] is False for record in records)
    checkpoints=[record for record in priority if record['verification_scope']]
    assert len(checkpoints)==3
    assert all(record.get('evidence_fixture') for record in checkpoints)
    original=s.recommended_standards(version='2026-11-27')
    assert all(record['source']['edition'] is None for record in original)
