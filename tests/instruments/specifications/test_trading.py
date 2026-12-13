import json
from dataclasses import replace
from datetime import date, time
from decimal import Decimal

import pytest

from commodex.core.calendar.sessions import SessionCalendar, SessionSchedule, SessionTemplate
from commodex.instruments.specifications import (
    ProductSpecification, SpecificationContext, SpecificationOverride, TradingSpecification,
)
from commodex.instruments.specifications.quotation import (
    PriceBoundsSpecification, PriceLimit, QuotationSpecification, TickContext, TickSizeSpecification,
)
from commodex.instruments.specifications.trading import (
    BlockTradeSpecification, ClearingSpecification, MinimumQuantityRule, OrderPermission,
    PositionLimitReference, TradeSizeSpecification, TradingSessionReference, TradingVenue,
)


def terms(**options):
    return TradingSpecification(venue=TradingVenue("exchange", "X"), matching_mechanism="continuous",
                                **options)


def product(trading, **options):
    return ProductSpecification(
        specification_id="TEST:OIL", version="1", product_id="OIL", commodity_id="CRUDE",
        name="Synthetic oil", instrument_type="future", market_type="exchange",
        quotation=QuotationSpecification(TickSizeSpecification(Decimal("0.05"), "bbl", "USD")),
        quantity={"unit": "bbl"}, lifecycle={"monthly": True}, settlement={"type": "cash"},
        trading=trading, **options,
    )


def round_trip(spec):
    restored = ProductSpecification.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert restored == spec
    assert restored.fingerprint() == spec.fingerprint()


def test_capabilities_and_external_rules():
    durations = ["day", "gtc"]
    permissions = [OrderPermission("limit", durations), OrderPermission("market", ["ioc", "fok"])]
    spec = terms(
        permissions=permissions, session=TradingSessionReference("CAL", ["continuous"]),
        trade_size=TradeSizeSpecification(minimum=2, maximum=50, increment=2, basis="lots"),
        block_trades=BlockTradeSpecification(True, 20),
        clearing=ClearingSpecification("required", ["HOUSE"]),
        position_limits=[PositionLimitReference("SPOT", version="2"),
                         PositionLimitReference("ALL", "accountability_threshold", "PROVIDER")],
    )
    durations.clear()
    permissions.clear()
    assert spec.supports("limit", "gtc")
    assert spec.supports("market", "ioc")
    assert not spec.supports("market", "gtc")
    spec.validate_trade_size(20, block=True)
    for amount in (1, 3, 52):
        with pytest.raises(ValueError):
            spec.validate_trade_size(amount)
    with pytest.raises(ValueError, match="block"):
        spec.validate_trade_size(18, block=True)
    assert spec.position_limits[1].provider_id == "PROVIDER"
    round_trip(product(spec))


def test_physical_quantity_and_bilateral_trading():
    spec = TradingSpecification(
        venue=TradingVenue("otc"), matching_mechanism="bilateral",
        trade_size=MinimumQuantityRule(1, "tonne", Decimal("0.25"), 100),
        block_trades=BlockTradeSpecification(False), clearing=ClearingSpecification("ineligible"),
    )
    spec.validate_trade_size(Decimal("1.25"))
    with pytest.raises(ValueError):
        spec.validate_trade_size(Decimal("1.33"))
    with pytest.raises(ValueError, match="ineligible"):
        spec.validate_trade_size(10, block=True)
    round_trip(replace(product(terms()), market_type="otc", venue_id=None, trading=spec))


def test_quotation_and_venue_limits():
    limits = PriceBoundsSpecification(order_entry=PriceLimit(upside=Decimal("0.1")))
    p = product(terms(price_limits=limits))
    assert p.get_price_increment() == Decimal("0.05")
    p.trading.validate_price(110, p.quotation, reference_price=100)
    with pytest.raises(ValueError):
        p.trading.validate_price(111, p.quotation, reference_price=100)
    with pytest.raises(ValueError, match="grid"):
        p.trading.validate_price(Decimal("99.99"), p.quotation, reference_price=100)
    with pytest.raises(ValueError, match="Settlement"):
        p.get_price_increment(context=TickContext(purpose="settlement"))
    round_trip(p)


def test_calendar_segment_and_closure():
    calendar = SessionCalendar("CAL", "UTC", (SessionSchedule((
        SessionTemplate("early", time(8), time(9), segment="auction"),
        SessionTemplate("regular", time(9), time(12)),
    )),))
    ref = TradingSessionReference("CAL", ["auction"])
    selected = ref.intervals(calendar, date(2027, 1, 4))
    assert [s.segment for s in selected] == ["auction"]
    assert ref.intervals(calendar, date(2027, 1, 3)) == ()
    with pytest.raises(ValueError):
        TradingSessionReference("OTHER").intervals(calendar, date(2027, 1, 4))


@pytest.mark.parametrize("status", ["close_only", "suspended", "delisted"])
def test_trading_restriction_on_contract_override(status):
    spec = product(terms())
    assert spec.is_tradeable(SpecificationContext(venue_id="X"))
    assert not spec.is_tradeable(SpecificationContext(venue_id="Y"))
    override = SpecificationOverride(spec.reference, "C1", {"trading": terms(status=status)}, "Test")
    restricted = spec.with_override(override)
    assert not restricted.is_tradeable()
    assert restricted.is_tradeable(closing_only=True) == (status == "close_only")
    assert not replace(restricted, status="suspended").is_tradeable(closing_only=True)
    assert spec.is_tradeable()


def test_invalid_combinations():
    with pytest.raises(ValueError, match="venue"):
        product(terms(), venue_id="OTHER")
    with pytest.raises(ValueError, match="Duplicate"):
        terms(permissions=[OrderPermission("limit", ["ioc"]), OrderPermission("limit", ["day"])])
    with pytest.raises(ValueError, match="Conflicting"):
        terms(trade_size=TradeSizeSpecification(minimum_block=20),
              block_trades=BlockTradeSpecification(True, 10))
    with pytest.raises(ValueError, match="maximum"):
        terms(trade_size=TradeSizeSpecification(maximum=10),
              block_trades=BlockTradeSpecification(True, 20))
    with pytest.raises(ValueError, match="Ineligible"):
        ClearingSpecification("ineligible", ["HOUSE"])
