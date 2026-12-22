"""Tests for the bundled reference data packages and the shared loader behind them."""

from __future__ import annotations

from decimal import Decimal

import pytest

from commodex.core.conventions import reference_data as conv_rd
from commodex.core.packaged_reference import PackagedReferenceData, ReferenceDataValidationError
from commodex.instruments.payoffs import reference_data as payoff_rd
from commodex.instruments.specifications import reference_data as spec_rd

PACKAGES = [conv_rd, payoff_rd, spec_rd]


@pytest.mark.parametrize("pkg", PACKAGES, ids=lambda p: p.__name__.split(".")[-2])
class TestEveryPackage:
    def test_exports_resolve(self, pkg) -> None:
        assert len(pkg.__all__) == len(set(pkg.__all__))
        for name in pkg.__all__:
            getattr(pkg, name)

    def test_schemas_load_as_copies(self, pkg) -> None:
        names = pkg.schema_names()
        assert names and list(names) == sorted(names)
        schema = pkg.get_schema(names[0])
        assert schema["$schema"].endswith("2020-12/schema") and "$id" in schema
        schema["mutated"] = True
        assert "mutated" not in pkg.get_schema(names[0])
        with pytest.raises(KeyError, match="available"):
            pkg.get_schema("no_such_schema")

    def test_every_manifest_entry_is_bundled(self, pkg) -> None:
        assert pkg.missing_files() == ()

    def test_documents_load_with_exact_numbers(self, pkg) -> None:
        docs = [d for d in pkg.document_names() if d.endswith(".json")]
        assert docs
        for doc in docs:
            pkg.load(doc)

    def test_paths_cannot_escape_the_folder(self, pkg) -> None:
        with pytest.raises(ValueError, match="inside"):
            pkg.load("../__init__.py")
        with pytest.raises(FileNotFoundError):
            pkg.load("examples/missing.json")


def test_document_names_rejects_unknown_folder() -> None:
    with pytest.raises(ValueError, match="folder"):
        spec_rd.document_names("schemas")


def test_manifest_paths_resolve_relative_to_the_manifest() -> None:
    entries = conv_rd.manifest_entries()
    assert [(e.path, e.adapter, e.schema) for e in entries] == [
        ("examples/synthetic_conventions.json", "json", "convention"),
        ("examples/synthetic_conventions.csv", "csv", "quotation"),
        ("examples/synthetic_gas_market_profile.json", "market_profile", "market_profile"),
    ]


def test_conventions_example_providers() -> None:
    json_ids = {str(s.convention_id) for s in conv_rd.example_provider().list_conventions()}
    assert json_ids == {"SYNTH.GAS.SETTLEMENT", "SYNTH.GAS.PAYMENT"}
    csv_provider = conv_rd.example_provider("examples/synthetic_conventions.csv")
    assert len(csv_provider.list_conventions()) == 2


def test_csv_loads_as_rows() -> None:
    rows = conv_rd.load("examples/synthetic_conventions.csv")
    assert rows[0]["convention_id"] and "param.tick_size" in rows[0]


def test_payoff_golden_values_and_schema_choice() -> None:
    golden = payoff_rd.golden_values()
    assert golden["forward"] == Decimal("5000")
    assert payoff_rd.payoff_schema_for({"payoff_type": "asian"}) == "asian"
    assert payoff_rd.payoff_schema_for({"payoff_type": "result"}) == "payoff"
    assert payoff_rd.payoff_schema_for({}) == "payoff"


def test_specification_example_parses_and_groups_are_exported() -> None:
    spec = spec_rd.load_specification()
    assert type(spec).__name__ == "ProductSpecification"
    assert spec_rd.GROUPS and spec_rd.SUBTYPES


class TestValidation:
    @pytest.fixture(autouse=True)
    def _needs_jsonschema(self) -> None:
        pytest.importorskip("jsonschema")

    def test_bundled_documents_match_their_schemas(self) -> None:
        conv_rd.validate_convention_records(conv_rd.load("examples/synthetic_conventions.json"))
        conv_rd.validate(conv_rd.load("examples/synthetic_gas_market_profile.json"), "market_profile")
        payoff_rd.validate_payoff(payoff_rd.load("examples/asian.json"))
        payoff_rd.validate_payoff(payoff_rd.load("templates/vanilla.json"))
        spec_rd.load_specification(validate_schema=True)

    def test_violations_are_reported_with_paths(self) -> None:
        doc = dict(payoff_rd.load("examples/asian.json"))
        doc.pop("payoff_id")
        found = payoff_rd.violations(doc, "payoff")
        assert found and found[0].path == "$"
        with pytest.raises(ReferenceDataValidationError) as info:
            payoff_rd.validate(doc, "payoff")
        assert info.value.schema == "payoff" and info.value.violations == found

    def test_bad_convention_record_is_named(self) -> None:
        doc = conv_rd.load("examples/synthetic_conventions.json")
        bad = {"conventions": [dict(doc["conventions"][0], version="not-a-version", extra_field=1)]}
        with pytest.raises(ReferenceDataValidationError, match="SYNTH.GAS.SETTLEMENT"):
            conv_rd.validate_convention_records(bad)

    def test_json_text_is_accepted(self) -> None:
        text = conv_rd._DATA.read_text("examples/synthetic_gas_market_profile.json")
        assert conv_rd.validate(text, "market_profile")["profile_id"]


def test_loader_on_a_package_without_reference_data() -> None:
    data = PackagedReferenceData("commodex.instruments.cashflows.settlement")
    assert data.schema_names() == ()
    assert data.document_names() == ()
