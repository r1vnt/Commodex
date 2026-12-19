from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal, localcontext

import pytest

import commodex.instruments.base as api
from commodex.instruments.base import (
    EconomicDirection, FixedQuantity, InstrumentLeg, InstrumentReference,
    InstrumentValidationContext, LegRole, UnderlyingReference, validate_leg,
)
from commodex.instruments.base.capabilities import require_capability
from commodex.instruments.base.exceptions import (
    InstrumentIdentityConflictError, InvalidInstrumentQuantityError,
    UnresolvedInstrumentQuantityError, UnsupportedInstrumentCapabilityError,
)
from commodex.instruments.base.notional import calculate_notional
from commodex.instruments.base.serialisation import deserialise_leg, serialise_leg
from commodex.instruments.base.versioning import InstrumentVersionStore
from commodex.instruments.specifications.quotation.price_scale import GB_PENCE


def test_exports_and_floating_leg():
    for symbol in api.__all__:
        assert getattr(api, symbol) is not None
    quantity = FixedQuantity(amount=Decimal("1000"), unit="bbl")
    leg = InstrumentLeg(
        leg_id="example-leg-1", role=LegRole.FLOATING,
        underlying_reference=UnderlyingReference(reference_id="oil", commodity_id="crude_oil"),
        quantity=quantity, direction=EconomicDirection.RECEIVE, currency="USD",
    )
    context = InstrumentValidationContext(require_quantity_definition=True)
    assert validate_leg(leg, context=context).is_valid
    assert not validate_leg(replace(leg, quantity=None), context=context).is_valid
    assert deserialise_leg(serialise_leg(leg)) == leg
    assert calculate_notional(leg.quantity, reference_price=2, currency="USD",
                              direction=EconomicDirection.PAY).amount == -2000


def test_leg_pin_is_checked_recursively():
    child = InstrumentLeg(leg_id="leg", instrument_reference=InstrumentReference(instrument_id="A", version="2"))
    parent = InstrumentLeg(leg_id="parent", child_legs=(child,))
    context = InstrumentValidationContext(pinned_versions={"A": "1"})
    assert "LEG_VERSION_CONFLICT" in {i.code for i in validate_leg(parent, context=context).issues}


def test_ambiguous_lot_size_and_wrong_currency():
    with pytest.raises(InvalidInstrumentQuantityError):
        FixedQuantity(amount=100, unit="bbl", quantity_per_lot=50)
    with pytest.raises(InvalidInstrumentQuantityError):
        FixedQuantity(amount=100, unit="bbl", lot_count=2)
    with pytest.raises(ValueError, match="currency"):
        calculate_notional(FixedQuantity(amount=5, unit="therm"), reference_price=100,
                           quote_scale=GB_PENCE, currency="USD")


def test_decimal_products_preserve_contractual_precision():
    with localcontext() as ctx:
        ctx.prec = 6
        quantity = FixedQuantity(amount=Decimal("123456.789"), unit="therm")
        result = calculate_notional(quantity, reference_price=123, currency="GBP", quote_scale=GB_PENCE)
        assert result.amount == Decimal("151851.85047")
        assert ctx.prec == 6


def test_conflicting_identity_does_not_replace_registered_terms():
    item = api.BaseInstrument(
        instrument_id="example", instrument_type="forward", version="1",
        specification_reference={"specification_id": "S", "version": "3"},
        terms=api.InstrumentTerms(),
    )
    with pytest.raises(UnresolvedInstrumentQuantityError):
        api.resolve_contract_quantity(item)
    with pytest.raises(UnsupportedInstrumentCapabilityError):
        require_capability(item, "exercisable")
    store = InstrumentVersionStore()
    at = datetime(2027, 1, 1, tzinfo=timezone.utc)
    first = store.register_version(item, recorded_at=at)
    changed = replace(item, terms=api.InstrumentTerms(quantity=FixedQuantity(amount=3, unit="bbl")))
    with pytest.raises(InstrumentIdentityConflictError):
        store.register_version(changed, recorded_at=at)
    assert store.list_versions(item.instrument_id) == (first,)
