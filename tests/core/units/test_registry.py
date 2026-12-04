"""Regression coverage for registry bootstrap and market quote parsing."""
import commodex.core.units.registry as _domain_registry

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pint

from commodex.core.units import registry as units
from commodex.core.units.config import load_desk_config as load_desk_config


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self._transaction = None
        if self._testMethodName in {"test_load_desk_config_from_mapping_and_json", "test_load_desk_config_from_yaml"}:
            self._transaction = _domain_registry._registry_transaction()
            self._transaction.__enter__()

    def tearDown(self):
        # A forced rollback also restores successful configuration registrations.
        if self._transaction is not None:
            reason = RuntimeError("restore registry after test")
            self._transaction.__exit__(RuntimeError, reason, None)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _domain_registry.verify_registry_integrity()

    def test_annual_capacity(self):
        annual_volume = _domain_registry.Q_(1, "bcma") * _domain_registry.Q_(365, "day")
        self.assertAlmostEqual(annual_volume.to("BSm3_15C_101325kPa_dry").magnitude, 1)

    def test_bootstrap_restores_strict_redefinitions(self):
        with self.assertRaises(pint.errors.RedefinitionError):
            _domain_registry.ureg.define("trading_year_365 = 366 * day")
        with self.assertRaises(pint.errors.RedefinitionError):
            _domain_registry.register_commodity_unit("regression_collision = meter = oil_barrel")

    def test_runtime_currency_and_aliases(self):
        # Registration is permanent process state: exercise it in a fresh interpreter.
        program = '''
from commodex.core.units import registry as units
units.register_currency("BTC", decimals=8, aliases=("XBT", "bitcoin"))
for code in ("BTC", "btc", "XBT", "BiTcOiN"):
    assert units.sanitize_unit_string(f"{code}/MWh") == "BTC / megawatt_hour"
    assert units.parse_quantity(1, f"{code}/MWh").units == units.ureg.Unit("BTC / megawatt_hour")
'''
        result = subprocess.run([sys.executable, "-B", "-c", program], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_liberian_symbol(self):
        self.assertEqual(_domain_registry.parse_quantity("L$100").units, _domain_registry.ureg.LRD)

    def test_default_currency_overrides_cached_quote(self):
        self.assertEqual(_domain_registry.sanitize_unit_string("$/bbl"), "USD / oil_barrel")
        self.assertEqual(_domain_registry.sanitize_unit_string("$/bbl", "CAD"), "CAD / oil_barrel")
        self.assertEqual(_domain_registry.sanitize_unit_string("$/bbl"), "USD / oil_barrel")
        with self.assertRaises(ValueError):
            _domain_registry.sanitize_unit_string("$/bbl", "EUR")

    def test_leading_decimal_quotes(self):
        for raw, magnitude in (("$.50/bbl", ".50"), ("-$.85/gal", "-.85"), ("$.5e2/bbl", "50")):
            self.assertEqual(_domain_registry.parse_quantity(raw).magnitude, Decimal(magnitude))

    def test_pressure_carbon_intensity_bullion_and_grid_units(self):
        self.assertEqual(_domain_registry.parse_quantity("14.73 psia").to("psi").magnitude, Decimal("14.73"))
        with self.assertRaises(pint.DimensionalityError):
            _domain_registry.parse_quantity("600 psig").to("psi")
        self.assertEqual(_domain_registry.parse_quantity("1 bara").to("bar").magnitude, 1)
        with self.assertRaises(pint.DimensionalityError):
            _domain_registry.parse_quantity("1 barg").to("bar")

        carbon_intensity = _domain_registry.Q_(35.5, "CI")
        self.assertEqual(carbon_intensity.dimensionality, (_domain_registry.ureg.gram / _domain_registry.ureg.megajoule).dimensionality)
        self.assertEqual(_domain_registry.Q_(1, "kgCO2e_per_MWh").to("kgCO2e / megawatt_hour").magnitude, 1)

        self.assertAlmostEqual(_domain_registry.Q_(1, "kilobar_gold").to("toz").magnitude, 32.1507465, places=6)
        self.assertEqual(_domain_registry.Q_(1, "ten_tola_bar").to("tola").magnitude, 10)
        self.assertEqual(_domain_registry.Q_(1, "good_delivery_gold").to("toz").magnitude, 400)
        self.assertEqual(_domain_registry.Q_(1, "good_delivery_silver").to("toz").magnitude, 1000)

        self.assertEqual(_domain_registry.Q_(1, "MW_per_minute").to("kW_per_minute").magnitude, 1000)
        self.assertEqual(_domain_registry.Q_(1, "C_rate").to("1 / hour").magnitude, 1)

    def test_latex_quantity_format(self):
        quantity = _domain_registry.Q_(75.5, "USD / oil_barrel")
        self.assertEqual(
            _domain_registry.format_quantity(quantity, style="latex", precision=2),
            r"75.50\,\frac{\mathrm{USD}}{\mathrm{bbl}}",
        )

    def test_standalone_unit_parser(self):
        self.assertEqual(_domain_registry.parse_unit("$/MMBtu"), _domain_registry.ureg.Unit("USD / MMBtu_it"))
        self.assertEqual(_domain_registry.parse_unit("c/bu"), _domain_registry.ureg.Unit("USD_cent / bushel"))
        parsed = _domain_registry.parse_unit(_domain_registry.ureg.Unit("oil_barrel"))
        self.assertEqual(parsed, _domain_registry.ureg.Unit("oil_barrel"))
        with self.assertRaises(ValueError):
            _domain_registry.parse_unit("")

    def test_fx_rate_classification(self):
        for expression in ("EUR / USD", "GBP / USD", "USD / JPY"):
            self.assertTrue(_domain_registry.is_fx_rate(_domain_registry.parse_unit(expression)))
            self.assertTrue(_domain_registry.is_fx_rate(_domain_registry.Q_(1, expression)))

        self.assertFalse(_domain_registry.is_fx_rate(_domain_registry.Q_(1, "USD")))
        self.assertFalse(_domain_registry.is_fx_rate(_domain_registry.Q_(1, "USD / oil_barrel")))
        self.assertFalse(_domain_registry.is_fx_rate("EUR / USD"))

    def test_dimensional_convertibility(self):
        self.assertTrue(_domain_registry.are_convertible("bbl", "gallon"))
        self.assertTrue(_domain_registry.are_convertible("cwt", "mt"))
        self.assertTrue(_domain_registry.are_convertible(_domain_registry.Q_(2, "bbl"), _domain_registry.ureg.Unit("gallon")))
        self.assertFalse(_domain_registry.are_convertible("bbl", "MWh"))
        self.assertFalse(_domain_registry.are_convertible("USD", "EUR"))
        self.assertFalse(_domain_registry.are_convertible("not_a_unit", "gallon"))

    def test_cache_miss_is_resolved_once(self):
        cache = _domain_registry.QuoteReplacementsMap()
        with patch.object(units, "_resolve_quote_expression", return_value="USD / meter") as resolve:
            with ThreadPoolExecutor(max_workers=8) as pool:
                values = list(pool.map(lambda _: cache["test_quote"], range(32)))
            self.assertEqual(values, ["USD / meter"] * 32)
            resolve.assert_called_once_with("test_quote")

    def test_registry_lock_is_reentrant(self):
        lock = _domain_registry._REGISTRY_LOCK
        self.assertTrue(lock.acquire())
        try:
            self.assertTrue(lock.acquire(blocking=False))
            lock.release()
        finally:
            lock.release()

    def test_load_desk_config_from_mapping_and_json(self):
        load_desk_config(
            {
                "currencies": [
                    {"code": "TSTCFG", "decimals": 4, "aliases": ["TSTC"]},
                ],
                "commodities": [
                    {"definition": "config_test_parcel = 3 * kilogram = ctp"},
                ],
            },
            freeze_after_load=False,
        )
        self.assertEqual(_domain_registry.Q_(1, "config_test_parcel").to("kilogram").magnitude, 3)
        self.assertEqual(_domain_registry.sanitize_unit_string("TSTC/MWh"), "TSTCFG / megawatt_hour")
        self.assertFalse(_domain_registry.is_registry_frozen())

        config = {
            "commodities": [
                {"definition": "json_config_test_unit = 5 * meter"},
            ],
        }
        with TemporaryDirectory() as directory:
            config_path = Path(directory) / "desk.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            load_desk_config(config_path, freeze_after_load=False)
        self.assertEqual(_domain_registry.Q_(1, "json_config_test_unit").to("meter").magnitude, 5)

    @unittest.skipUnless(find_spec("yaml"), "PyYAML is optional")
    def test_load_desk_config_from_yaml(self):
        with TemporaryDirectory() as directory:
            config_path = Path(directory) / "desk.yaml"
            config_path.write_text(
                "commodities:\n  - definition: yaml_config_test_unit = 7 * meter\n",
                encoding="utf-8",
            )
            load_desk_config(config_path, freeze_after_load=False)
        self.assertEqual(_domain_registry.Q_(1, "yaml_config_test_unit").to("meter").magnitude, 7)

    def test_load_desk_config_freezes_after_bootstrap(self):
        code = (
            "from commodex.core.units.config import load_desk_config; "
            "from commodex.core.units.registry import is_registry_frozen, register_commodity_unit; "
            "load_desk_config({'commodities': [{'definition': 'boot_config_unit = 2 * meter'}]}); "
            "assert is_registry_frozen(); "
            "\ntry: register_commodity_unit('late_config_unit = 3 * meter')"
            "\nexcept RuntimeError: pass"
            "\nelse: raise AssertionError('registry accepted registration after freeze')"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parents[3],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_multiple_independent_registry_instances_and_context_switching(self):
        reg_a = _domain_registry.create_registry(
            currencies=[{"code": "DSKA", "decimals": 2}],
            commodities=[{"definition": "desk_bag = 60 * kilogram"}],
            freeze=True,
        )
        reg_b = _domain_registry.create_registry(
            currencies=[{"code": "DSKB", "decimals": 2}],
            commodities=[{"definition": "desk_bag = 70 * kilogram"}],
            freeze=False,
        )
        self.assertTrue(_domain_registry.is_registry_frozen(registry=reg_a))
        self.assertFalse(_domain_registry.is_registry_frozen(registry=reg_b))
        self.assertFalse(_domain_registry.is_registry_frozen())
        with self.assertRaises(pint.UndefinedUnitError):
            _domain_registry.parse_unit("desk_bag")

        with _domain_registry.use_registry(reg_a):
            self.assertIs(_domain_registry.get_active_registry(), reg_a)
            qa = reg_a.Quantity(Decimal(2), _domain_registry.parse_unit("desk_bag"))
            self.assertEqual(qa.to("kilogram").magnitude, Decimal(120))
            with self.assertRaises(_domain_registry.ForeignRegistryError):
                _domain_registry.validate_registry_quantity(reg_b.Quantity(1, "kilogram"))

        with _domain_registry.use_registry(reg_b):
            qb = reg_b.Quantity(Decimal(2), _domain_registry.parse_unit("desk_bag"))
            self.assertEqual(qb.to("kilogram").magnitude, Decimal(140))


if __name__ == "__main__":
    unittest.main()
