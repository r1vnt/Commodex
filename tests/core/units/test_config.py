"""Configuration schemas, format parity, atomicity and cache invalidation."""
import commodex.core.units.registry as _domain_registry
import json
from pathlib import Path
import pytest
import pint
import commodex.core.units as u
from commodex.core.units.registry import _registry_transaction as _registry_transaction


@pytest.mark.parametrize('extension',['mapping','json','yaml'])
def test_configuration_formats_agree_and_rollback_outer_transaction(extension,tmp_path):
    payload={'commodities':[{'definition':'checklist_parcel = 3 * kilogram'}]}
    if extension == 'mapping': source=payload
    else:
        source=tmp_path/('desk.'+extension)
        if extension == 'json': source.write_text(json.dumps(payload),encoding='utf-8')
        else:
            yaml=pytest.importorskip('yaml')
            source.write_text(yaml.safe_dump(payload),encoding='utf-8')
    before=_domain_registry.get_registry_definition_hash()
    class Rollback(Exception): pass
    with pytest.raises(Rollback):
        with _registry_transaction():
            u.load_desk_config(source,freeze_after_load=False)
            assert u.Q_(2,'checklist_parcel').to('kg').magnitude == 6
            assert _domain_registry.get_registry_definition_hash() != before
            raise Rollback()
    assert _domain_registry.get_registry_definition_hash() == before
    with pytest.raises(pint.UndefinedUnitError): u.parse_unit('checklist_parcel')


@pytest.mark.parametrize('payload',[[],{'currencies':{}},{'commodities':'kg'},{'currencies':[{}]},{'commodities':[{'definition':42}]}])
def test_configuration_schema_rejects_invalid_shapes_without_partial_registration(payload):
    before=_domain_registry.get_registry_definition_hash()
    with pytest.raises((TypeError,ValueError)):
        u.load_desk_config(payload,freeze_after_load=False)
    assert _domain_registry.get_registry_definition_hash() == before


def test_duplicate_and_conflicting_definitions_are_atomic():
    before=_domain_registry.get_registry_definition_hash()
    with pytest.raises((ValueError,pint.PintError)):
        u.load_desk_config({'commodities':[{'definition':'checklist_duplicate = 2 * kg'},{'definition':'checklist_duplicate = 3 * kg'}]},freeze_after_load=False)
    assert _domain_registry.get_registry_definition_hash() == before


def test_multi_tenant_desk_configuration_isolation():
    from decimal import Decimal as D
    from commodex.core.units.advanced import DeskTenant, DeskTenantManager, desk_tenant_context, get_active_tenant

    before = _domain_registry.get_registry_definition_hash()
    mgr = DeskTenantManager()
    crude_desk = mgr.create_tenant(
        "crude_eu",
        {"commodities": [{"definition": "tenant_lot = 1000 * oil_barrel"}]},
        policy="strict",
    )
    agri_desk = mgr.create_tenant(
        "agri_us",
        {"commodities": [{"definition": "tenant_lot = 5000 * bushel"}]},
        policy="research",
    )
    assert mgr.tenant_ids == ("agri_us", "crude_eu")
    assert get_active_tenant() is None

    # Conflicting 'tenant_lot' unit definitions coexist safely without mutating global ureg
    mt = crude_desk.convert(crude_desk.Q_(D(1), "tenant_lot"), "metric_ton", assay=u.CrudeAssay.brent())
    assert mt.magnitude > D(130)

    with mgr.activate("agri_us") as active:
        assert get_active_tenant() is agri_desk
        assert u.get_conversion_policy() == u.ConversionPolicy.RESEARCH
        assert active.Q_(D(2), "tenant_lot").to("bushel").magnitude == D(10000)

    with desk_tenant_context(crude_desk):
        assert get_active_tenant() is crude_desk
        assert u.get_conversion_policy() == u.ConversionPolicy.STRICT

    assert _domain_registry.get_registry_definition_hash() == before
    assert not u.is_registry_frozen()
    with pytest.raises(pint.UndefinedUnitError):
        u.parse_unit("tenant_lot")

    mgr.unregister("agri_us")
    with pytest.raises(KeyError):
        mgr.get("agri_us")
    with pytest.raises(ValueError):
        DeskTenant(tenant_id="", registry=crude_desk.registry)

