"""Public export integrity and high-level converter entry points."""
import commodex.core.units.assays.energy.biofuels as _domain_assays_energy_biofuels
import commodex.core.units.assays.energy.ngl as _domain_assays_energy_ngl
import commodex.core.units.assays.metals.ores as _domain_assays_metals_ores
import commodex.core.units.assays.metals.battery_materials as _domain_assays_metals_battery_materials
import commodex.core.units.assays.energy.nuclear as _domain_assays_energy_nuclear
import commodex.core.units.assays.energy.biomass as _domain_assays_energy_biomass
import commodex.core.units.assays.industrial.petrochemicals as _domain_assays_industrial_petrochemicals
import commodex.core.units.assays.metals.precious_metals as _domain_assays_metals_precious_metals
import commodex.core.units.assays.industrial.fertilisers as _domain_assays_industrial_fertilisers
import commodex.core.units.assays.energy.bitumen as _domain_assays_energy_bitumen
import commodex.core.units.assays.energy.petcoke as _domain_assays_energy_petcoke
import commodex.core.units.assays.industrial.chemicals as _domain_assays_industrial_chemicals
import commodex.core.units.assays.metals.ferroalloys as _domain_assays_metals_ferroalloys
import commodex.core.units.assays.metals.alloys as _domain_assays_metals_alloys

from decimal import Decimal
import unittest

from commodex.core.units import conversions as c
from commodex.core.units.registry import ureg as ureg


class ConversionExportTests(unittest.TestCase):
    def test_exports_exist_and_are_unique(self):
        self.assertEqual(len(c.__all__), len(set(c.__all__)))
        missing = [name for name in c.__all__ if name not in c.__dict__]
        self.assertEqual(missing, [])

    def test_star_import_matches_public_exports(self):
        namespace = {}
        exec("from commodex.core.units.conversions import *", namespace)
        self.assertEqual(set(namespace) - {"__builtins__"}, set(c.__all__))
        for name in c.__all__:
            self.assertIs(namespace[name], c.__dict__[name])

    def test_domain_converter_entry_points(self):
        cases = (
            ("biofuel", _domain_assays_energy_biofuels.BiofuelAssay.ethanol(), "kg", "MJ"),
            ("ngl", _domain_assays_energy_ngl.NGLAssay.propane(), "kg", "MJ"),
            ("ore", _domain_assays_metals_ores.OreAssay.iron_ore_62fe(), "wmt", "dmt"),
            ("battery_material", _domain_assays_metals_battery_materials.BatteryMaterialAssay.spodumene_sc6(), "kg", "g"),
            ("uranium", _domain_assays_energy_nuclear.UraniumAssay.leu_4_5pct(), "kg", "MWh"),
            ("biomass", _domain_assays_energy_biomass.BiomassAssay.industrial_pellets_i2(), "kg", "MJ"),
            ("petrochem", _domain_assays_industrial_petrochemicals.PetrochemAssay.benzene(), "m^3", "kg"),
            ("bullion", _domain_assays_metals_precious_metals.BullionAssay.gold_dore(), "kg", "g"),
            ("fertilizer", _domain_assays_industrial_fertilisers.FertilizerAssay.uan_32(), "m^3", "kg"),
            ("bitumen", _domain_assays_energy_bitumen.BitumenAssay.pen_60_70(), "m^3", "kg"),
            ("petcoke", _domain_assays_energy_petcoke.PetcokeAssay.usgc_fuel_grade_65s(), "kg", "MJ"),
            ("chemical", _domain_assays_industrial_chemicals.ChemicalAssay.caustic_soda_50pct(), "kg", "mol"),
            ("ferroalloy", _domain_assays_metals_ferroalloys.FerroalloyAssay.silicomanganese(), "m^3", "kg"),
            ("metal_alloy", _domain_assays_metals_alloys.MetalAlloyAssay.cartridge_brass_c260(), "m^3", "kg"),
        )
        for name, assay, source, target in cases:
            with self.subTest(converter=name):
                converter = getattr(c, "convert_" + name)
                self.assertIn("convert_" + name, c.__all__)
                quantity = ureg.Quantity(Decimal("10"), source)
                result = converter(quantity, target, assay=assay)
                self.assertGreater(result.magnitude, 0)
                self.assertIsInstance(result.magnitude, Decimal)
                restored = converter(result, source, assay=assay)
                self.assertAlmostEqual(float(restored.magnitude), 10)
                with self.assertRaises(TypeError):
                    converter(quantity, target, assay=object())


if __name__ == "__main__":
    unittest.main()
