"""Instrument exception contracts and integration at domain boundaries."""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from commodex.core.conventions.exceptions import CommodexError, ConventionError, REDACTED_VALUE
from commodex.core.units.exceptions import CommodityUnitError
from commodex.instruments.base import exceptions as exc
from commodex.instruments.base.base import BaseInstrument
from commodex.instruments.base.dependencies import resolve_dependencies
from commodex.instruments.base.identifiers import validate_instrument_id
from commodex.instruments.base.quantity import FixedQuantity, VariableQuantity, resolve_contract_quantity
from commodex.instruments.base.references import resolve_reference
from commodex.instruments.base.types import InstrumentTerms, SpecificationReference
from commodex.instruments.base.validation import validate_complete
from commodex.instruments.specifications.exceptions import InvalidSpecificationError


def test_hierarchy_and_unique_codes():
    errors = exc.ALL_INSTRUMENT_EXCEPTIONS
    assert len(errors) == len({cls.default_code for cls in errors}) == 36
    assert set(errors) == {getattr(exc, name) for name in exc.__all__
                           if name.endswith("Error") and name != "CommodexError"}
    assert issubclass(exc.InstrumentError, CommodexError)
    for cls in errors:
        assert issubclass(cls, exc.InstrumentError)
        assert cls("problem").code == cls.default_code
        if cls is not exc.InstrumentError:
            assert cls.default_code.startswith(tuple(exc.ERROR_CODE_PREFIXES.values()))
    assert issubclass(exc.CircularInstrumentDependencyError, exc.InstrumentDependencyError)
    assert issubclass(exc.IncompatibleReferenceVersionError, exc.InstrumentReferenceError)
    assert issubclass(exc.IncompleteInstrumentError, exc.InstrumentValidationError)


def test_portable_redacted_diagnostics():
    error = exc.InstrumentProviderError(
        "Provider rejected request", instrument_id="I", provider_id="P",
        field_path="credentials.password", actual="sensitive", expected="another secret",
        context={"nested": {"api_key": "sensitive"}, "amount": Decimal("1.25")},
    )
    data = json.loads(json.dumps(error.to_dict()))
    assert data["actual"] == data["expected"] == data["context"]["nested"]["api_key"] == REDACTED_VALUE
    assert data["context"]["amount"] == "1.25"
    assert error.dotted_field_path == "credentials.password"
    assert data["code"] == "INST_PROV_ERROR"


def instrument():
    return BaseInstrument(
        instrument_id="I", version="1", instrument_type="spot", terms=InstrumentTerms(),
        specification_reference=SpecificationReference(specification_id="S", version="1"),
    )


@pytest.mark.parametrize("source", [
    InvalidSpecificationError("Rejected", specification_id="S"),
    ConventionError("Convention failed"),
    CommodityUnitError("Unknown physical unit"),
])
def test_original_failure_survives_reference_resolution_and_report(source):
    class Resolver:
        def resolve(self, *args, **kwargs):
            raise source

    item = instrument()
    with pytest.raises(exc.UnresolvedInstrumentReferenceError) as caught:
        resolve_reference(item.specification_reference, resolver=Resolver())
    assert caught.value.__cause__ is source
    report = validate_complete(item, providers={"specification": Resolver()})
    assert not report.is_valid
    with pytest.raises(exc.InstrumentValidationError) as raised:
        report.raise_for_errors()
    assert isinstance(raised.value, ValueError)
    assert raised.value.issues == report.issues
    assert isinstance(raised.value.__cause__, exc.InstrumentProviderError)
    assert raised.value.__cause__.__cause__ is source
    assert "cause" not in json.loads(json.dumps(raised.value.to_dict()))["issues"][0]


def test_typed_failures():
    with pytest.raises(exc.InvalidInstrumentIdError):
        validate_instrument_id("UTI:TRADE")
    with pytest.raises(exc.InvalidInstrumentQuantityError):
        FixedQuantity(unit="bbl", quantity_per_lot=-1)
    with pytest.raises(exc.UnresolvedInstrumentQuantityError):
        resolve_contract_quantity(VariableQuantity(unit="bbl", input_key="VOLUME"))
    with pytest.raises(exc.MissingInstrumentDependencyError) as missing:
        resolve_dependencies(instrument(), allow_unresolved=False)
    assert missing.value.context["missing"] == ["S"]
    with pytest.raises(exc.IncompleteInstrumentError):
        validate_complete(instrument(), raise_on_error=True)
    with pytest.raises(exc.IncompatibleReferenceVersionError) as mismatch:
        resolve_reference(instrument().specification_reference, policy="pinned",
                          resolver=lambda *args, **kwargs: SimpleNamespace(version="2"))
    assert (mismatch.value.expected, mismatch.value.actual) == ("1", "2")
