"""Shared support (registry, migrations, fingerprints, serialisation, batch) and the thin futures layers on it."""

from __future__ import annotations

import ast
import dataclasses
from datetime import UTC, date, datetime
from decimal import Decimal as D
from enum import StrEnum
from pathlib import Path

import pytest

from commodex.instruments import futures as fu
from commodex.instruments.base import support
from commodex.instruments.base.exceptions import InstrumentSerialisationError
from commodex.instruments.cashflows.references import PartyReference
from commodex.instruments.forwards.registry import ForwardRegistry
from commodex.instruments.futures import batch as fbatch
from commodex.instruments.futures import fingerprinting as ffp
from commodex.instruments.futures import positions as fp
from commodex.instruments.futures import registry as freg
from commodex.instruments.futures import serialisation as fser
from commodex.instruments.futures import settlement as fs
from commodex.instruments.futures import versioning as fver
from commodex.instruments.futures.expiry import CascadeRule, CascadeStep
from commodex.instruments.spot.registry import SpotRegistry

from .test_expiry import BRENT, MONTH, QUARTER, YEAR, trade, utc

ROOT = Path(__file__).resolve().parents[3] / "src" / "commodex" / "instruments"


class Kind(StrEnum):
    THING = "thing"
    RESOLVER = "resolver"


class Things(support.InstrumentRegistry):
    entry_kinds = Kind
    default_namespace = "things"


class TestSharedRegistry:
    def test_versions_aliases_dates_deprecation_and_override(self) -> None:
        registry = Things()
        registry.register("thing", "A", 1, version="1", effective_to=date(2026, 12, 31), aliases=("alpha",))
        registry.register("thing", "A", 2, version="10", effective_from=date(2027, 1, 1))
        assert registry.get("thing", "alpha", effective_date=date(2026, 6, 1)) == 1
        with pytest.raises(support.RegistryLookupError, match="Ambiguous"):
            registry.get("thing", "A")
        assert registry.get("thing", "A", latest=True) == 2  # "10" > "1" numerically
        with pytest.raises(support.DuplicateRegistrationError, match="override"):
            registry.register("thing", "A", 3, version="1", on_duplicate="replace")
        registry.register("thing", "A", 3, version="1", on_duplicate="replace", override=True)
        registry.register("thing", "B", 4, deprecation=support.Deprecation(since=date(2026, 1, 1), reason="old",
                                                                          replacement="A"))
        with pytest.warns(DeprecationWarning, match="use A"):
            registry.get("thing", "B")
        with pytest.raises(support.InstrumentRegistry.validation_error, match="callable"):
            registry.register("resolver", "R", 5)
        target = Things(namespace="global")
        assert registry.mount(target, namespace_prefix="vendor.") == 3

    def test_each_family_is_a_thin_subclass(self) -> None:
        for cls in (ForwardRegistry, SpotRegistry, freg.FuturesRegistry):
            assert issubclass(cls, support.InstrumentRegistry)
            source = (ROOT / cls.__module__.split("instruments.")[1].replace(".", "/")).with_suffix(".py")
            tree = ast.parse(source.read_text(encoding="utf-8"))
            defined = {n.name for c in tree.body if isinstance(c, ast.ClassDef) and c.name == cls.__name__
                       for n in c.body if isinstance(n, ast.FunctionDef)}
            assert not defined & {"register", "resolve_entry", "list_entries", "unregister", "mount"}


class TestFuturesRegistry:
    def test_products_and_rules_are_checked_and_build_a_cascade_map(self) -> None:
        registry = freg.FuturesRegistry()
        registry.register_product(YEAR)
        with pytest.raises(fu.FuturesValidationError, match="product_id"):
            registry.register("product", "WRONG", YEAR)
        rule = CascadeRule(rule_id="Y", parent_product_id="DEBY", steps=(
            CascadeStep(child_product=MONTH, unit="month", count=3), CascadeStep(child_product=QUARTER, unit="month",
                                                                                  span=3)))
        registry.register_cascade_rule(rule)
        assert registry.cascade_map().rules == (rule,)
        with pytest.raises(fu.FuturesValidationError, match="DeadlineRule"):
            registry.register("deadline_rules", "X", ())
        with pytest.raises(fu.FuturesRegistryLookupError):
            registry.get("product", "MISSING")


class TestSchemaFingerprintsAndSerialisation:
    def test_migrations_upgrade_step_by_step_and_refuse_loops(self) -> None:
        schema = support.SchemaMigrations("t/2", family="test")
        schema.register("t/1", "t/2", lambda d: ("t/2", d[1], d[2]))
        assert schema.migrate(("t/1", "x", ""))[0] == "t/2"
        with pytest.raises(InstrumentSerialisationError, match="loop"):
            schema.register("t/2", "t/1", lambda d: d)
        assert fver.migrate_document((fver.SCHEMA_VERSION, "x", "")) == (fver.SCHEMA_VERSION, "x", "")

    def test_futures_round_trip_and_fingerprints(self) -> None:
        assert fser.from_json(fser.to_json(BRENT)) == BRENT
        assert ffp.fingerprint_future(BRENT) == ffp.fingerprint_future(fser.from_json(fser.to_json(BRENT)))
        rebooked = dataclasses.replace(BRENT, instrument_id="OTHER")
        assert ffp.fingerprint_future(rebooked) != ffp.fingerprint_future(BRENT)
        assert ffp.economic_identity(rebooked) == ffp.economic_identity(BRENT)
        assert ffp.economic_identity(BRENT).startswith("FUT-")
        assert support.domain_digest("futures", "definition", "1", fser.dumps_value(BRENT)) == \
            ffp.fingerprint_future(BRENT)
        with pytest.raises(fu.FuturesSerialisationError, match="Cannot serialise"):
            fser.to_json(object())


class TestFuturesBatch:
    def test_batch_equals_building_each_chain_alone(self) -> None:
        ledger = fp.PositionLedger.with_accounts({"A1": "net", "A2": "net"})
        ledger = ledger.record_trade(trade(BRENT, "T1", "A1", "buy", 10, "70", utc(2027, 1, 27, 15)))
        ledger = ledger.record_trade(trade(BRENT, "T2", "A2", "sell", 4, "70.2", utc(2027, 1, 27, 15)))
        sessions = [fs.ChainSession(session=date(2027, 1, d), closes_at=utc(2027, 1, d, 19, 30),
                                    cutoff=utc(2027, 1, d, 21), payment_date=date(2027, 1, d + 1)) for d in (27, 28)]
        prices = fs.SettlementPriceBook.of([fs.SettlementPrice(
            instrument_id=BRENT.instrument_id, session=date(2027, 1, d), price=D(v),
            published_at=utc(2027, 1, d, 19, 45), received_at=utc(2027, 1, d, 20), source="S")
            for d, v in ((27, "70.50"), (28, "69.80"))])
        shared = {"instrument": BRENT, "clearing_house": PartyReference(party_id="CCP", role="clearing_house"),
                  "sessions": sessions, "prices": prices, "ledger": ledger,
                  "known_at": datetime(2027, 2, 1, tzinfo=UTC)}
        requests = [{"chain_id": a, "account_id": a, "holder": PartyReference(party_id=a, role="holder")}
                    for a in ("A1", "A2")] + [{"chain_id": "BAD", "account_id": "NOPE",
                                               "holder": PartyReference(party_id="X", role="holder")}]
        items = fbatch.build_chains(requests, shared=shared, workers=2)
        assert [i.key for i in items] == ["A1", "A2", "BAD"] and not items[2].ok
        alone = fs.build_chain(**shared, **requests[0])
        assert ffp.fingerprint_result(items[0].result) == ffp.fingerprint_result(alone)
        totals, missing = fbatch.money_totals(items)
        assert totals == {"USD": D(10) * 1000 * D("-0.20") + D(-4) * 1000 * D("-0.40")} and missing == ("BAD",)
