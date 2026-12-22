from dataclasses import dataclass
from datetime import date

import pytest

from commodex.core.conventions.exceptions import (
    AmbiguousConventionError,
    ConventionAliasError,
    ConventionNotFoundError,
    DuplicateConventionError,
)
from commodex.core.conventions.settlement import (
    NettingConvention,
    SettlementConvention,
    SettlementConventionRegistry,
    SettlementReference,
)
from commodex.core.conventions.types import EffectivePeriod

V1 = SettlementConvention("ICE.BRENT", "1", "cash", effective_period=EffectivePeriod(end=date(2025, 1, 1)))
V2 = SettlementConvention("ICE.BRENT", "2", "cash", effective_period=EffectivePeriod(start=date(2025, 1, 1)))
NET = NettingConvention("ISDA.NET", "1")


def test_register_get_by_version_date_and_kind():
    reg = SettlementConventionRegistry([V1, V2, NET])
    assert len(reg) == 3
    assert reg.get("ICE.BRENT", "2") is V2
    assert reg.get("ICE.BRENT", on=date(2024, 6, 1)) is V1
    assert reg.get("ICE.BRENT", on=date(2025, 6, 1)) is V2
    assert reg.get("ISDA.NET") is NET  # no effective_period: always in force
    assert reg.get("ISDA.NET", kind=NettingConvention) is NET
    with pytest.raises(ConventionNotFoundError):
        reg.get("ISDA.NET", kind=SettlementConvention)
    with pytest.raises(AmbiguousConventionError) as info:
        reg.get("ICE.BRENT")
    assert info.value.available_versions == ("1", "2")
    with pytest.raises(ConventionNotFoundError):
        reg.get("ICE.BRENT", "9")
    assert reg.resolve(SettlementReference("ICE.BRENT", "1")) is V1
    assert reg.resolve(V2.reference) is V2


def test_aliases_listing_and_duplicates():
    reg = SettlementConventionRegistry()
    reg.register(V1, aliases="BRENT")
    reg.register(V2)
    assert reg.get("BRENT", "1") is V1
    assert "BRENT" in reg and reg.contains("ICE.BRENT", "2")
    assert reg.versions("BRENT") == ("1", "2")
    assert dict(reg.aliases()) == {"BRENT": "ICE.BRENT"}
    with pytest.raises(DuplicateConventionError):
        reg.register(V1)
    reg.register(NET)
    with pytest.raises(ConventionAliasError):
        reg.register(SettlementConvention("OTHER", "1", "cash"), aliases=("BRENT",))
    with pytest.raises(ConventionAliasError):
        reg.register(SettlementConvention("OTHER", "2", "cash"), aliases=("ISDA.NET",))
    assert reg.list_conventions(kind=NettingConvention) == (NET,)
    assert [c.version for c in reg.list_conventions()] == ["1", "2", "1"]


def test_unregister_and_copy_isolation():
    reg = SettlementConventionRegistry([V1, V2])
    reg.register(NET, aliases=("NET",))
    clone = reg.copy()
    reg.unregister("ICE.BRENT", "1")
    assert reg.versions("ICE.BRENT") == ("2",)
    assert clone.versions("ICE.BRENT") == ("1", "2")
    reg.unregister("NET")  # by alias, all versions; alias is dropped
    assert "ISDA.NET" not in reg and "NET" not in dict(reg.aliases())
    with pytest.raises(ConventionNotFoundError):
        reg.unregister("ISDA.NET")


def test_third_party_conventions_and_type_errors():
    @dataclass(frozen=True)
    class DeskRule:
        convention_id: str
        version: str

    reg = SettlementConventionRegistry([DeskRule("desk:T+2", "1")])
    assert reg.get("desk:T+2").version == "1"
    with pytest.raises(TypeError):
        reg.register(object())
    with pytest.raises(TypeError):
        reg.get("desk:T+2", on="2026-01-01")  # type: ignore[arg-type]
