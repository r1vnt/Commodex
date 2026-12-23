"""Section 26: forward factory and registry."""

from __future__ import annotations

import warnings
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from commodex.instruments.forwards import (
    ForwardContext,
    ForwardDeliveryTerms,
    ForwardValidationError,
)
from commodex.instruments.forwards import contracts as c
from commodex.instruments.forwards import environmental as env
from commodex.instruments.forwards import pricing as p
from commodex.instruments.forwards.energy import CrudeOilForward
from commodex.instruments.forwards.factory import ForwardFactory as F
from commodex.instruments.forwards.quantities import QuantityAmount
from commodex.instruments.forwards.registry import (
    Deprecation,
    DuplicateForwardRegistrationError,
    ForwardFamily,
    ForwardRegistry,
    ForwardRegistryLookupError,
)
from commodex.instruments.forwards.resolution import ResolutionInputs, resolve_forward
from commodex.instruments.observables.types import ObservableReference, ObservationKey

TRADE = date(2027, 1, 4)
QUOTE = {"currency": "USD", "quotation_unit": "USD/bbl"}
APRIL = ForwardDeliveryTerms(delivery_start=date(2027, 4, 1), delivery_end=date(2027, 4, 30))
BASE = {"instrument_id": "F1", "trade_date": TRADE, "specification": "SPEC", "quantity": (10000, "bbl"),
        "delivery": APRIL, "maturity_date": date(2027, 4, 30)}


def fixing(name, day):
    return c.PriceFixing(name=name, reference=ObservableReference(observable_id=name),
                         key=ObservationKey(observation_date=day))


class TestFactory:
    def test_create_and_contract_builders(self) -> None:
        inst = F.create(commodity="OIL", pricing=p.fixed_price(70, **QUOTE), **BASE)
        assert inst.commodity.commodity_id == "OIL" and inst.quantity_terms.quantity == 10000
        assert inst.settlement_terms.settlement_method == "physical" and inst.settlement_terms.settlement_currency == "USD"
        assert F.create(commodity="OIL", pricing=p.fixed_price(70, **QUOTE),
                        **{**BASE, "quantity": QuantityAmount(5, "bbl")}).quantity_terms.quantity == 5
        physical = F.deliverable(direction="buy", commodity="OIL", pricing=p.fixed_price(70, **QUOTE), **BASE)
        assert not physical.financial
        cash = F.cash_settled(direction="sell", reference=fixing("IDX", date(2027, 4, 30)), commodity="OIL",
                              pricing=p.fixed_price(70, **QUOTE), **BASE)
        assert cash.financial and cash.direction == "sell"
        with pytest.raises(ForwardValidationError):
            F.create(commodity="OIL", pricing=p.fixed_price(70, **QUOTE), **{**BASE, "quantity": 10})
        with pytest.raises(ForwardValidationError):
            F.cash_settled(direction="buy", reference=fixing("IDX", date(2027, 4, 30)), commodity="OIL",
                           pricing=p.fixed_price(70, **QUOTE), settlement="physical", **BASE)

    def test_average_price_and_basis(self) -> None:
        fixings = [fixing(f"D{d}", date(2027, 4, d)) for d in (10, 20)]
        cash = F.average_price(fixings=fixings, contract_price=70, direction="buy", commodity="OIL", **QUOTE, **BASE)
        assert cash.financial and cash.instrument.pricing_terms.fixed_price == 70
        physical = F.average_price(fixings=fixings, direction="buy", commodity="OIL", **QUOTE, **BASE)
        assert not physical.financial and len(physical.get_fixings()) == 2
        basis = F.basis(reference_a=fixing("A", date(2027, 4, 30)), reference_b=fixing("B", date(2027, 4, 30)),
                        contract_basis=5, direction="buy", commodity="OIL", **QUOTE, **BASE)
        assert basis.financial and {f.name for f in basis.get_fixings()} >= {"A", "B"}

    def test_strip(self) -> None:
        terms = {k: v for k, v in BASE.items() if k not in ("instrument_id", "delivery", "maturity_date")}
        strip = F.strip(strip_id="Q2", periods=[(date(2027, 4, 1), date(2027, 4, 30)),
                                                (date(2027, 5, 1), date(2027, 5, 31))],
                        commodity="OIL", pricing=p.fixed_price(70, **QUOTE), **terms)
        assert [str(f.instrument_id) for f in strip.forwards] == ["Q2-20270401", "Q2-20270501"]
        assert strip.forwards[1].delivery_terms.delivery_end == date(2027, 5, 31)
        with pytest.raises(ForwardValidationError):
            F.strip(strip_id="X", periods=[], commodity="OIL", pricing=p.fixed_price(70, **QUOTE), **terms)

    def test_sector_constructors_wrap_shared_contracts(self) -> None:
        cash = F.crude_oil(direction="buy", reference=fixing("BRENT", date(2027, 4, 30)), form="cash_settled",
                           pricing=p.fixed_price(70, **QUOTE), **BASE)
        assert isinstance(cash, CrudeOilForward) and cash.financial
        assert cash.contract.instrument.commodity.commodity_id == "crude_oil"
        with pytest.raises(ForwardValidationError):
            F.crude_oil(direction="buy", form="cash_settled", pricing=p.fixed_price(70, **QUOTE), **BASE)
        criteria = env.EligibilityCriteria(programme_id="EU-ETS", registry_id="UR", compliance_periods=("2027",),
                                           accepted_verification=())
        eua = F.carbon_allowance(direction="buy", criteria=criteria, scheme="EU ETS",
                                 pricing=p.fixed_price(80, currency="EUR", quotation_unit="EUR/tCO2e"),
                                 **{**BASE, "quantity": (1000, "tCO2e")})
        assert isinstance(eua, env.CarbonAllowanceForward)
        assert eua.contract.instrument.settlement_terms.settlement_method == "registry"
        assert F.freight is not None and "freight" in F.families

    def test_registry_backed_products(self) -> None:
        registry = F.default_registry()
        assert registry.get("family", "crude_oil").wrapper is CrudeOilForward

        class Product:
            product_id = "BRENT-FWD"

            def create_instrument(self, **terms):
                return F.create(commodity="OIL", pricing=p.fixed_price(70, **QUOTE), **terms)

        registry.register_product(Product(), effective_from=date(2026, 1, 1))
        inst = F.from_product("BRENT-FWD", registry=registry, **BASE)
        assert inst.commodity.commodity_id == "OIL"
        with pytest.raises(ForwardValidationError):
            F.from_product("BRENT-FWD", **BASE)


class TestRegistry:
    def test_versions_aliases_and_effective_dates(self) -> None:
        registry = ForwardRegistry()
        registry.register("pricing", "fixed", p.fixed_price, version="1", effective_to=date(2027, 1, 1),
                          aliases=("fixed_price",))
        registry.register("pricing", "fixed", p.floating_price, version="2", effective_from=date(2027, 1, 1))
        assert registry.get("pricing", "fixed_price", effective_date=date(2026, 6, 1)) is p.fixed_price
        assert registry.get("pricing", "fixed", effective_date=date(2027, 6, 1)) is p.floating_price
        with pytest.raises(ForwardRegistryLookupError, match="Ambiguous"):
            registry.get("pricing", "fixed")
        assert registry.resolve_entry("pricing", "fixed", version="2").qualified_name == "forwards:pricing:fixed@2"
        with pytest.raises(ForwardRegistryLookupError):
            registry.get("pricing", "fixed", namespace="other", version="1")

    def test_duplicates_overrides_and_aliases(self) -> None:
        registry = ForwardRegistry()
        registry.register("quantity", "fixed", "policy-a", aliases=("constant",))
        with pytest.raises(DuplicateForwardRegistrationError):
            registry.register("quantity", "fixed", "policy-b")
        assert registry.register("quantity", "fixed", "policy-b", on_duplicate="keep").value == "policy-a"
        with pytest.raises(DuplicateForwardRegistrationError, match="override"):
            registry.register("quantity", "fixed", "policy-b", on_duplicate="replace")
        registry.register("quantity", "fixed", "policy-b", on_duplicate="replace", override=True)
        assert registry.get("quantity", "constant") == "policy-b"
        with pytest.raises(DuplicateForwardRegistrationError):
            registry.register("quantity", "other", "policy-c", aliases=("constant",))
        with pytest.raises(DuplicateForwardRegistrationError):
            registry.register("quantity", "constant", "policy-d")  # the name is already an alias
        with pytest.raises(ForwardValidationError):
            registry.register("resolver", "bad", "not callable")
        with pytest.raises(ForwardValidationError):  # a family's identifier must be its family_id
            registry.register("family", "y", ForwardFamily(family_id="x", sector="energy"))

    def test_deprecation_namespaces_and_mounting(self) -> None:
        registry = ForwardRegistry(namespace="acme")
        registry.register("delivery", "old_profile", "profile", deprecation=Deprecation(
            since=date(2026, 1, 1), reason="superseded", replacement="new_profile"))
        registry.register("delivery", "new_profile", "profile-2", namespace="acme")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            assert registry.get("delivery", "old_profile") == "profile"
        assert "new_profile" in str(caught[0].message)
        assert [e.identifier for e in registry.list_entries("delivery", include_deprecated=False)] == ["new_profile"]
        target = ForwardRegistry(namespace="instruments")
        assert registry.mount(target, namespace_prefix="ext.") == 2
        assert target.get("delivery", "new_profile", namespace="ext.acme") == "profile-2"
        removed = registry.unregister("delivery", "new_profile", version="1")
        assert removed.value == "profile-2" and not registry.contains("delivery", "new_profile")


class TestValuationChanges:
    def test_physical_is_not_complex_and_floating_k_and_collateral(self) -> None:
        from commodex.instruments.forwards import market_data as md

        pay = date(2027, 5, 10)
        context = ForwardContext(as_of=datetime(2027, 5, 1, tzinfo=UTC))
        physical = F.deliverable(direction="buy", commodity="OIL", pricing=p.fixed_price(70, **QUOTE), **BASE)
        inputs = md.valuation_inputs(physical, context, inputs=ResolutionInputs(payment_date=pay),
                                     forward_price=72, discount_factor=D("0.99"))
        assert inputs.physical and inputs.complexity == () and inputs.simple_formula_applicable

        class Clearing:
            def get_clearing_record(self, instrument_id, *, context):
                return "CCP-RULEBOOK"

        cleared = md.valuation_inputs(physical, ForwardContext(as_of=context.as_of.value, clearing_provider=Clearing()),
                                      inputs=ResolutionInputs(payment_date=pay), forward_price=72, discount_factor=1)
        assert "collateral" in cleared.complexity and cleared.collateral == "CCP-RULEBOOK"
        a = fixing("A", date(2027, 4, 29))
        floating = F.deliverable(direction="buy", commodity="OIL", pricing=p.differential_price(a, 2, **QUOTE), **BASE)
        from commodex.instruments.observables.types import Observation, ObservationValue

        record = Observation(observation_id="A", observable_reference=a.reference, observation_key=a.key,
                             value=ObservationValue(value_type="decimal", value=D(80), unit="USD/bbl", currency="USD"),
                             published_at=datetime(2027, 4, 30, tzinfo=UTC), status="final")
        open_ = md.valuation_inputs(floating, context, inputs=ResolutionInputs(payment_date=pay))
        assert open_.contract_price is None and "contract_price" in open_.missing
        fixed = md.valuation_inputs(floating, context, inputs=ResolutionInputs(payment_date=pay,
                                                                               observations=(record,)))
        assert fixed.contract_price == 82 and fixed.contract_price_source == "determined"
        assert resolve_forward(floating, context, ResolutionInputs(payment_date=pay)).pricing.status == "partial"
