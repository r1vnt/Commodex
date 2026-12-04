"""The physical src/commodex/ layout contains canonical implementations and clean re-exports."""
import importlib
import pickle
from pathlib import Path

from tests.core.units._test_layout import check


def test_exact_library_layout_and_documentation():
    check(Path(__file__).resolve().parents[3])


def test_assays_are_defined_in_their_canonical_modules():
    import commodex.units as units
    from commodex.units import advanced

    targets = {
        "CrudeAssay": "assays.energy.petroleum",
        "RefineryCrudeAssay": "assays.energy.refining",
        "GasAssay": "assays.energy.natural_gas",
        "CoalAssay": "assays.energy.coal",
        "GrainAssay": "assays.agriculture.grains",
        "WheatQualitySpec": "assays.agriculture.grains",
        "PulseAssay": "assays.agriculture.pulses",
        "OreAssay": "assays.metals.ores",
        "RefinedMetalAssay": "assays.metals.refined_metals",
        "ChemicalAssay": "assays.industrial.chemicals",
        "IndustrialGasAssay": "assays.industrial.industrial_gases",
        "CarbonDioxideAssay": "assays.environmental.carbon_dioxide",
        "WaterAssay": "assays.environmental.water",
    }
    for name, module in targets.items():
        cls = getattr(units, name) if name in units.__all__ else getattr(advanced, name)
        assert cls.__module__ == "commodex.core.units." + module
        assert getattr(importlib.import_module(cls.__module__), name) is cls
    assert "class CrudeAssay" not in (Path(units.__file__).resolve().parents[1] / "core/units/conversions.py").read_text(encoding="utf-8")
    for name in units.__all__:
        value = getattr(units, name)
        if isinstance(value, type) and name.endswith("Assay") and name != "HeatContentAssay":
            assert value.__module__.startswith("commodex.core.units.assays."), (name, value.__module__)


def test_conventional_reexports_and_pickle_class_references_work():
    import commodex.units as units
    from commodex.core.units.assays.metals.refined_metals import RefinedMetalAssay
    from commodex.core.units.conversions import CrudeAssay

    assert CrudeAssay is units.CrudeAssay
    assert RefinedMetalAssay is units.RefinedMetalAssay
    assert pickle.loads(pickle.dumps(CrudeAssay.brent())) == CrudeAssay.brent()
