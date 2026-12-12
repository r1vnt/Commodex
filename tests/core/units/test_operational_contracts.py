"""Public imports, assay round trips, quote arbitrage and startup lifecycle."""
import commodex.core.units.registry as _domain_registry
import commodex.core.units.assays.metals.ores as _domain_assays_metals_ores
import commodex.core.units.assays.energy.refining as _domain_assays_energy_refining
import commodex.core.units.heat_content as _domain_heat_content
import commodex.core.units.assays.metals.battery_materials as _domain_assays_metals_battery_materials
import commodex.core.units.assays.metals.precious_metals as _domain_assays_metals_precious_metals
import commodex.core.units.assays.agriculture.livestock as _domain_assays_agriculture_livestock
import commodex.core.units.assays.agriculture.seafood as _domain_assays_agriculture_seafood
import commodex.core.units.assays.agriculture.poultry as _domain_assays_agriculture_poultry
import commodex.core.units.conversions as _domain_conversions
import commodex.core.units.agricultural_specs as _domain_agricultural_specs
import commodex.core.units.assays.energy.petroleum as _domain_assays_energy_petroleum
import commodex.core.units.assays.agriculture.grains as _domain_assays_agriculture_grains
import commodex.core.units.assays.energy.biofuels as _domain_assays_energy_biofuels
import commodex.core.units.assays.energy.ngl as _domain_assays_energy_ngl
import commodex.core.units.assays.agriculture.vegetable_oils as _domain_assays_agriculture_vegetable_oils
import commodex.core.units.assays.agriculture.softs as _domain_assays_agriculture_softs

from decimal import Decimal
import inspect
import subprocess
import sys
import unittest
from unittest.mock import patch

import pint

import commodex.core.units as units
from commodex.core.units import agricultural_specs as agricultural
from commodex.core.units import config
from commodex.core.units import conversions
import commodex.core.units.conversions as converters
from commodex.core.units import currencies
from commodex.core.units import heat_content
import commodex.core.units.quote_parser as quote_parsing
from commodex.core.units import registry
from tests.core.units.test_agricultural_specs import agricultural_presets
from tests.core.units.test_registry_compatibility import assay_presets


class OperationalContracts(unittest.TestCase):
    def test_public_surface_is_complete_and_unique(self):
        from importlib import import_module
        from commodex.core.units import advanced,experimental
        names=set()
        for tier in (units,advanced,experimental):
            expected=set(tier.__all__)
            self.assertEqual(len(expected),len(tier.__all__))
            self.assertFalse(names & expected)
            names.update(expected)
            namespace={}
            exec("from "+tier.__name__+" import *",namespace)
            self.assertEqual(set(namespace)-{"__builtins__"},expected)
            for name in expected:
                value=getattr(tier,name)
                self.assertIs(namespace[name],value)
                owner=getattr(value,"__module__",None)
                if owner and owner.startswith("commodex."):
                    self.assertIs(value,getattr(import_module(owner),getattr(value,"__name__",name)))

    def test_new_units_and_case_sensitive_nuclear_labels(self):
        for source, target, expected in (
            ("bushel_canola", "pound", 50), ("bushel_rice", "pound", 45),
            ("kgU", "kilogram", 1), ("mtU", "kilogram", 1000),
            ("tU", "kilogram", 1000), ("mtu", "kilogram", 10),
            ("kVA", "watt", 1000), ("MVA", "watt", 1e6),
            ("kVAR", "watt", 1000), ("MVAR", "watt", 1e6),
        ):
            with self.subTest(source=source):
                self.assertEqual(units.Q_(1, source).to(target).magnitude, expected)
        self.assertEqual(units.parse_unit("SWU").dimensionality, {"[separative_work]": 1})
        for minor in ("zac", "zarc", "ZAc", "ZARC"):
            self.assertEqual(units.parse_quantity(f"25 {minor}/mt").units, units.parse_unit("ZAR_cent/mt"))
        for absolute, gauge, neutral in (("kpaa", "kpag", "kPa"), ("mpaa", "mpag", "MPa"), ("paa", "pag", "Pa")):
            converted = units.convert(units.Q_(Decimal(0), gauge), absolute)
            self.assertAlmostEqual(float(converted.to("Pa").magnitude), 101325)
            restored = units.convert(converted, gauge)
            self.assertAlmostEqual(float(restored.magnitude), 0)
            self.assertEqual(units.Q_(1, absolute).to(neutral).magnitude, 1)
        _domain_registry.verify_registry_integrity()

    def test_every_assay_class_has_a_decimal_round_trip(self):
        # One representative per class; the existing preset suites exhaust the
        # individual products. Explicit processing models use explicit inverses.
        examples = {}
        for _, assay in list(assay_presets()) + list(agricultural_presets()):
            examples.setdefault(type(assay), assay)
        examples[_domain_assays_metals_ores.BulkOreAssay] = _domain_assays_metals_ores.BulkOreAssay(moisture_fraction=.08)
        examples[_domain_assays_energy_refining.RefineryCrudeAssay] = _domain_assays_energy_refining.RefineryCrudeAssay(
            _domain_assays_energy_petroleum.CrudeAssay.brent(),
            (_domain_assays_energy_refining.DistillationCut("whole", 0, 800, 100, 100, .84),),
        )
        examples[_domain_heat_content.HeatContentAssay] = _domain_heat_content.HeatContentAssay(ncv=units.Q_(18, "MJ/kg"))
        expected_classes = {
            value for module in (conversions, agricultural, heat_content)
            for value in vars(module).values()
            if inspect.isclass(value) and value.__name__ in getattr(module, "_LEGACY_EXPORTS", module.__all__) and value.__name__.endswith("Assay")
        }
        self.assertEqual(set(examples), expected_classes)
        special_methods = {
            _domain_assays_metals_battery_materials.BatteryMaterialAssay: ("wmt_to_dmt", "dmt_to_wmt"),
            _domain_assays_metals_precious_metals.BullionAssay: ("gross_to_fine", "fine_to_gross"),
            _domain_assays_agriculture_livestock.LivestockDairyAssay: ("live_to_carcass_mass", "carcass_to_live_mass"),
            _domain_assays_agriculture_seafood.SeafoodAssay: ("whole_to_edible", "edible_to_whole"),
            _domain_assays_agriculture_poultry.PoultryEggAssay: ("live_to_rtc_mass", "rtc_to_live_mass"),
        }
        representatives = {}
        for name in tuple(units.ureg._units):
            # Resolve atomic aliases before parsing, including upstream Unicode names.
            unit = units.ureg.Unit(units.ureg.get_name(name))
            representatives.setdefault(unit.dimensionality, unit)
        for name in ("kg", "m^3", "mol", "MJ", "scf", "Nm3"):
            unit = units.parse_unit(name)
            representatives[unit.dimensionality] = unit
        for cls, assay in examples.items():
            with self.subTest(assay=cls.__name__):
                original = units.Q_(Decimal("2.5"), "kg")
                if cls in special_methods:
                    forward, backward = special_methods[cls]
                    if forward == "wmt_to_dmt":
                        original = units.Q_(Decimal("2.5"), "wmt")
                    converted = getattr(assay, forward)(original)
                    restored = getattr(assay, backward)(converted)
                elif cls is _domain_assays_energy_refining.RefineryCrudeAssay:
                    converted = units.convert(original, "oil_barrel", assay=assay.bulk)
                    restored = units.convert(converted, original.units, assay=assay.bulk)
                elif cls is _domain_assays_metals_ores.BulkOreAssay:
                    original = units.Q_(Decimal("2.5"), "wmt")
                    converted = units.convert(original, "dmt", assay=assay)
                    restored = units.convert(converted, original.units, assay=assay)
                else:
                    context = assay.as_context()
                    edges = [(a, b) for a, b in context.funcs if (b, a) in context.funcs and not any("currency_" in str(dim) for dim in (a, b))]
                    self.assertTrue(edges, cls.__name__)
                    source, target = edges[0]
                    original = units.Q_(Decimal("2.5"), representatives[units.ureg.get_dimensionality(source)])
                    with units.ureg.context(context):
                        converted = original.to(representatives[units.ureg.get_dimensionality(target)])
                        restored = converted.to(original.units)
                self.assertIsInstance(converted.magnitude, Decimal)
                self.assertIsInstance(restored.magnitude, Decimal)
                self.assertAlmostEqual(float(restored.to(original.units).magnitude), 2.5, places=7)

    def test_compound_quotes_through_master_router(self):
        rates = {"EUR": Decimal(".9"), "GBP": Decimal(".8")}
        cases = [
            ("EUR/MWh", "USD/MMBtu", None),
            ("p/th", "$/MMBtu", None),
            ("c/bu", "$/mt", _domain_assays_agriculture_grains.GrainAssay.corn_56lb()),
            ("$/gal", "$/mt", _domain_assays_energy_biofuels.BiofuelAssay.ethanol()),
            ("$/gal", "$/mt", _domain_assays_energy_ngl.NGLAssay.propane()),
            ("$/gal", "$/mt", _domain_assays_agriculture_vegetable_oils.OliveOilAssay.extra_virgin_evoo()),
        ]
        for source, target, assay in cases:
            for amount in (Decimal("125.123456789"), Decimal(0), Decimal(-10)):
                with self.subTest(source=source, target=target, assay=type(assay).__name__, amount=amount):
                    original = units.Q_(amount, units.parse_unit(source))
                    converted = units.convert(original, target, assay=assay, rates=rates)
                    restored = units.convert(converted, original.units, assay=assay, rates=rates)
                    self.assertIsInstance(converted.magnitude, Decimal)
                    self.assertIsInstance(restored.magnitude, Decimal)
                    self.assertAlmostEqual(float(restored.magnitude), float(amount), places=7)
        energy = units.convert(units.Q_(Decimal(1), "EUR/MWh"), "USD/MMBtu", rates=rates)
        expected = Decimal(1) / rates["EUR"] * Decimal("1055.05585262") / Decimal(3600)
        self.assertAlmostEqual(float(energy.magnitude), float(expected), places=12)

    def test_auto_wrappers_use_master_but_processing_modes_remain_explicit(self):
        cases = (
            (_domain_agricultural_specs.convert_softs, _domain_assays_agriculture_softs.SoftsAssay.raw_sugar_no11(), "raw_to_processed"),
            (_domain_agricultural_specs.convert_livestock_dairy, _domain_assays_agriculture_livestock.LivestockDairyAssay.live_cattle_standard(), "live_to_carcass"),
        )
        for converter, assay, mode in cases:
            with patch.object(conversions, "convert", wraps=_domain_conversions.convert) as master:
                result = converter(units.Q_(Decimal(10), "kg"), "g", assay=assay)
                master.assert_called_once()
                self.assertEqual(result.magnitude, 10000)
            with patch.object(conversions, "convert", side_effect=AssertionError("processing used master")):
                result = converter(units.Q_(Decimal(10), "kg"), "kg", assay=assay, mode=mode)
                self.assertIsInstance(result.magnitude, Decimal)

    def test_custom_latent_heat_round_trip_and_explicit_crude_calorific_data(self):
        for magnitude in (18., Decimal(18)):
            original = units.Q_(magnitude, "MJ/kg")
            dry = _domain_heat_content.as_received_to_dry(original, 20, kind="ncv", latent_heat_mj_per_kg_water=Decimal("2.5"), method="latent_water")
            restored = _domain_heat_content.dry_to_as_received(dry, 20, kind="ncv", latent_heat_mj_per_kg_water=Decimal("2.5"), method="latent_water")
            self.assertAlmostEqual(float(restored.magnitude), float(magnitude), places=12)
            self.assertIsInstance(restored.magnitude, type(magnitude))
        for invalid in (-1, 0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                _domain_heat_content.dry_to_as_received(units.Q_(18, "MJ/kg"), 20, latent_heat_mj_per_kg_water=invalid)
        crude = _domain_assays_energy_petroleum.CrudeAssay.brent()
        with self.assertRaisesRegex(ValueError, "Supply at least one"):
            units.convert(units.Q_(1, "oil_barrel"), "MMBtu", assay=crude)
        explicit = _domain_heat_content.heat_content_from_assay(
            crude, ncv=units.Q_(42, "MJ/kg"), density=units.Q_(crude.density_kg_per_m3, "kg/m^3"),
        )
        original = units.Q_(Decimal(1), "oil_barrel")
        energy = units.convert(original, "MMBtu", assay=crude, heat_content=explicit)
        restored = units.convert(energy, original.units, assay=crude, heat_content=explicit)
        self.assertAlmostEqual(float(restored.magnitude), 1, places=12)

    def test_incompatible_and_nonfinite_inputs_fail_loudly(self):
        with self.assertRaisesRegex(ValueError, "FX rates"):
            units.convert(units.Q_(1, "USD"), "EUR")
        with self.assertRaises(pint.DimensionalityError):
            units.convert(units.Q_(1, "oil_barrel"), "mt")
        with self.assertRaisesRegex(ValueError, "Supply at least one"):
            units.convert(units.Q_(1, "kg"), "MJ", assay=_domain_assays_agriculture_grains.GrainAssay.corn_56lb())
        # Tagged pressure dimensionality alone never replaces datum routing.
        with self.assertRaises(ValueError):
            units.convert(units.Q_(-1, "psia"), "psig")
        absolute = units.convert(units.Q_(0, "psig"), "psia")
        self.assertAlmostEqual(float(absolute.magnitude), _domain_conversions.STANDARD_ATMOSPHERE_PSI)
        for magnitude in (Decimal(-1), float("nan"), Decimal("Infinity"), float("-inf")):
            with self.subTest(magnitude=magnitude), self.assertRaises(ValueError):
                units.convert(units.Q_(magnitude, "kg"), "g")

    def test_desk_lifecycle_and_lossless_custom_serialisation(self):
        script = '''
from decimal import Decimal
import pint
import commodex.core.units as u
application = pint.get_application_registry().get()
u.load_desk_config({
    "currencies": [{"code": "LIFECYCLECCY", "decimals": 8, "symbols": ["LC$"]}],
    "commodities": [{"definition": "lifecycle_parcel = 123 * kilogram"}],
})
assert u.is_registry_frozen()
for action in (lambda: u.register_currency("FROZENCCY", decimals=2),
               lambda: u.register_commodity_unit("frozen_parcel = kilogram")):
    try: action()
    except RuntimeError: pass
    else: raise AssertionError("Registration after freeze succeeded")
original = u.Q_(Decimal("1234567890.000000000123400"), "LIFECYCLECCY/lifecycle_parcel")
restored = u.quantity_from_dict(u.quantity_to_dict(original))
assert restored.units == original.units
assert str(restored.magnitude) == str(original.magnitude)
with u.sandbox_registry() as sandbox:
    sandbox.define("sandbox_lifecycle_parcel = 7 * kilogram")
    assert "sandbox_lifecycle_parcel" not in u.ureg
assert u.is_registry_frozen()
assert pint.get_application_registry().get() is application
u.verify_registry_integrity()
'''
        completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)


if __name__ == "__main__":
    unittest.main()
