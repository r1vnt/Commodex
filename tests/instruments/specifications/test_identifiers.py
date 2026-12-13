from datetime import date

import pytest

from commodex.core.calendar.prompt_codes import parse_month_code
from commodex.core.units.identifiers import compute_figi_check_digit
from commodex.instruments import specifications as sp


PRODUCT = sp.ProductId("COMMODEX:ENERGY:CRUDE_OIL:NYMEX:WTI:FUTURE")
OTHER = sp.ProductId("COMMODEX:ENERGY:NATURAL_GAS:ICE:TTF:FUTURE")
DEC = sp.InstrumentId(f"{PRODUCT}:2027-12")
JAN = sp.InstrumentId(f"{PRODUCT}:2028-01")
CHANGE = date(2027, 1, 1)
BEFORE = date(2026, 12, 31)
UTI = "12345678901234567890TRADE1"


def test_canonical_identity_and_calendar_prompt():
    assert sp.ProductId(PRODUCT.lower()) == PRODUCT
    assert sp.get_identifier_namespace(PRODUCT) == "COMMODEX"
    assert sp.IdentifierRegistry().resolve_identifier(DEC) == DEC
    symbol = sp.parse_identifier("EXCHANGE_CONTRACT_CODE:NYMEX:CLZ27")
    assert sp.get_identifier_namespace(symbol) == "NYMEX"
    assert symbol.contract_month(product_code="CL", reference_date=BEFORE) == parse_month_code(
        "Z27", reference_date=BEFORE
    )
    with pytest.raises(ValueError):
        symbol.contract_month(product_code="NG", reference_date=BEFORE)
    with pytest.raises(ValueError):
        sp.ProductId("COMMODEX:OIL::FUTURE")


def test_all_schemes_roundtrip():
    stem = "BBG000B9XRY"
    examples = [
        PRODUCT, "EXCHANGE_PRODUCT_CODE:NYMEX:CL", "EXCHANGE_CONTRACT_CODE:NYMEX:CLZ27",
        "MIC:xnym", "ISIN:us0378331005", f"FIGI:{stem}{compute_figi_check_digit(stem)}",
        "CFI:FXXXXX", "UPI:QZ1234567890", f"UTI:{UTI}", "BLOOMBERG_TICKER:CLZ7 Comdty",
        "RIC:ClZ7", "BROKER_SYMBOL:desk:CL", "CLEARING_CODE:ccp:oil",
        "INTERNAL:etrm:001", "BENCHMARK:provider:Oil", "CUSTOM:local:A:b",
    ]
    parsed = [sp.parse_identifier(item) for item in examples]
    assert {item.scheme for item in parsed} == set(sp.IdentifierScheme)
    for item in parsed:
        assert sp.validate_identifier(item)
        assert sp.parse_identifier(str(item)) == item
    assert sp.normalise_identifier("mic:xnym") == "XNYM"
    assert sp.normalise_identifier("RIC:ClZ7") == "ClZ7"


@pytest.mark.parametrize("bad", [
    "unknown:a", "MIC:abc", "CFI:123456", "ISIN:US0378331000", "FIGI:BAD",
    "UPI:QZ1", "UTI:TRADE", "CUSTOM::code", "RIC:  ", "CL",
])
def test_bad_symbols(bad):
    with pytest.raises(ValueError):
        sp.validate_identifier(bad)


def test_symbol_reuse_rename_and_migration():
    registry = sp.IdentifierRegistry()
    old = "EXCHANGE_PRODUCT_CODE:OLD:CL"
    new = "EXCHANGE_PRODUCT_CODE:NEW:WTI"
    new_period = sp.EffectivePeriod(start=CHANGE)
    assignment = sp.register_alias(old, PRODUCT, registry=registry)
    assert registry.detect_identifier_collision(old, OTHER, effective_period=new_period)
    closed = registry.retire_alias(assignment, end=CHANGE)
    assert assignment.effective_period.end is None
    assert closed.effective_period.end == CHANGE
    with pytest.raises(LookupError):
        registry.retire_alias(assignment, end=CHANGE)
    assert not sp.detect_identifier_collision(old, OTHER, effective_period=new_period, registry=registry)
    registry.register_alias(old, OTHER, effective_period=new_period)
    registry.register_alias(new, PRODUCT, effective_period=new_period)
    assert sp.resolve_alias(old, effective_date=BEFORE, registry=registry) == PRODUCT
    assert sp.resolve_identifier(old, effective_date=CHANGE, registry=registry) == OTHER
    with pytest.raises(sp.AmbiguousIdentifierError):
        registry.resolve_alias(old)
    assert [row.identifier.value for row in sp.get_identifier_history(PRODUCT, registry=registry)] == [
        "CL", "WTI"
    ]
    assert len(registry.get_identifier_history(old)) == 2
    assert sp.reverse_map_identifier(PRODUCT, effective_date=CHANGE, registry=registry) == (
        sp.parse_identifier(new),
    )
    with pytest.raises(LookupError):
        registry.resolve_alias(new, effective_date=BEFORE)


def test_namespaced_lookup_and_crosswalk():
    registry = sp.IdentifierRegistry()
    registry.register_alias("CL", PRODUCT, scheme="broker_symbol", namespace="desk1")
    registry.register_alias("CL", OTHER, scheme="broker_symbol", namespace="desk2")
    registry.register_alias("CUSTOM:my-system:oil", PRODUCT)
    with pytest.raises(sp.AmbiguousIdentifierError):
        registry.resolve_alias("BROKER_SYMBOL:CL")
    result = sp.map_identifier("CL", "custom", scheme="broker_symbol", namespace="desk1",
                               target_namespace="my-system", registry=registry)
    assert str(result) == "CUSTOM:my-system:oil"
    assert registry.detect_identifier_collision(result, OTHER)
    with pytest.raises(sp.IdentifierCollisionError):
        registry.register_alias(result, OTHER)
    assert registry.resolve_identifier(result) == PRODUCT
    registry.register_alias(result, OTHER, allow_ambiguous=True)
    with pytest.raises(sp.AmbiguousIdentifierError):
        registry.resolve_identifier(result)


def test_nonunique_attributes_and_transaction_relationships():
    registry = sp.IdentifierRegistry()
    for instrument in (DEC, JAN):
        registry.link_transaction(UTI, instrument)
        registry.register_alias("MIC:XNYM", instrument)
        registry.register_alias("CFI:FXXXXX", instrument)
    assert registry.instruments_for_transaction(f"UTI:{UTI}") == (DEC, JAN)
    assert len(registry.get_identifier_history("MIC:XNYM")) == 2
    assert len(registry.reverse_map_identifier(DEC)) == 2
    for symbol in ("MIC:XNYM", "CFI:FXXXXX", f"UTI:{UTI}"):
        with pytest.raises(ValueError):
            registry.resolve_identifier(symbol)
    with pytest.raises(ValueError):
        registry.register_alias(f"UTI:{UTI}", DEC)
    with pytest.raises(ValueError):
        sp.InstrumentId(f"UTI:{UTI}")
    with pytest.raises(TypeError):
        registry.link_transaction(UTI, PRODUCT)
    with pytest.raises(ValueError):
        registry.register_alias("EXCHANGE_CONTRACT_CODE:NYMEX:CLZ27", PRODUCT)
