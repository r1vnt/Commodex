"""Regression test suite guarding critical specification edge cases."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.specifications.currency import (
    CurrencySpecification,
    QuotationCurrencySpecification,
    SettlementCurrencySpecification,
)
from commodex.instruments.specifications.integration import calculate_power_delivery_exposure
from commodex.instruments.specifications.pricing import (
    FixedPriceSpecification,
    PricingSpecificationScope,
)
from commodex.instruments.specifications.registry import SpecificationRegistry
from commodex.instruments.specifications.serialisation import (
    fingerprint,
    from_bytes,
    from_json,
    to_bytes,
    to_json,
)
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.enums import InstrumentType, MarketType


def test_regression_bytes_json_fingerprint_stability() -> None:
    spec = ProductSpecification(
        specification_id="REG.BYTES.1",
        version="1.0.0",
        product_id="P_REG",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FUTURE,
        name="Regression Bytes Roundtrip",
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": Decimal("0.01")},
        quantity={"lot_size": Decimal("1000"), "quantity_unit": "bbl"},
        settlement={"method": "cash", "currency": "USD", "benchmark_id": "BMK"},
        lifecycle={"expiry": "monthly"},
    )
    assert from_bytes(to_bytes(spec)) == spec
    assert from_json(to_json(spec, canonical=True)) == spec
    assert fingerprint(from_bytes(to_bytes(spec))) == fingerprint(spec)


def test_regression_atomic_alias_cycle_rollback() -> None:
    reg = SpecificationRegistry()
    reg.register_alias("ALIAS.A", "SPEC.TARGET")
    with pytest.raises(ValueError, match="Circular"):
        reg.register_alias("SPEC.TARGET", "ALIAS.A")
    # Alias graph remains uncorrupted after rejected cycle
    assert reg.resolve_alias("ALIAS.A") == "SPEC.TARGET"


def test_regression_product_fixed_price_and_reporting_currency_guards() -> None:
    with pytest.raises(ValueError, match="cannot hardcode a trade-specific amount"):
        FixedPriceSpecification(
            currency="USD",
            quotation_unit="bbl",
            amount=Decimal("75"),
            scope=PricingSpecificationScope.PRODUCT,
        )
    with pytest.raises(ValueError, match="Reporting currency"):
        CurrencySpecification(
            quotation=QuotationCurrencySpecification(currency="USD"),
            settlement=SettlementCurrencySpecification(currency="USD"),
            metadata={"reporting_currency": "EUR"},
        )


def test_regression_dst_power_hours_spring_and_autumn() -> None:
    spring = calculate_power_delivery_exposure(date(2027, 3, 28), date(2027, 3, 29), mw_rate=Decimal("1"), timezone="Europe/London")
    autumn = calculate_power_delivery_exposure(date(2027, 10, 31), date(2027, 11, 1), mw_rate=Decimal("1"), timezone="Europe/London")
    assert spring.actual_hours == Decimal("23")
    assert autumn.actual_hours == Decimal("25")
