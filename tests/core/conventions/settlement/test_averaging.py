from datetime import date, timedelta
from decimal import Decimal

import pytest

from commodex.core.conventions import RoundingMode, settlement
from commodex.core.conventions.settlement import (
    AveragingConvention,
    AveragingMethod,
    AveragingObservation,
    CashReferenceMethod,
    GeometricDomainPolicy,
    MedianRule,
    SettlementPeriod,
    TrimRule,
    arithmetic_mean,
    averaging,
    calculate_settlement_average,
    delivery_hour_weighted_mean,
    geometric_mean,
    median_price,
    quantity_weighted_mean,
    time_weighted_mean,
    trimmed_mean,
    volume_weighted_mean,
)


@pytest.mark.parametrize("name", averaging.__all__)
def test_public_exports(name):
    assert name in settlement.__all__
    assert getattr(settlement, name) is getattr(averaging, name)


def test_all_nine_averaging_methods_exist():
    expected = (
        "ARITHMETIC_MEAN",
        "QUANTITY_WEIGHTED_MEAN",
        "VOLUME_WEIGHTED_MEAN",
        "TIME_WEIGHTED_MEAN",
        "DELIVERY_HOUR_WEIGHTED_MEAN",
        "GEOMETRIC_MEAN",
        "MEDIAN",
        "TRIMMED_MEAN",
        "CUSTOM_AGGREGATION",
    )
    assert tuple(m.name for m in AveragingMethod) == expected


def test_arithmetic_and_weighted_means_including_negative_prices():
    # Equal-weighted with negative power prices
    assert arithmetic_mean([Decimal("-20"), Decimal("10"), Decimal("40")]) == Decimal("10")

    # Quantity-weighted: (-10*100 + 30*300) / 400 = 8000 / 400 = 20
    assert quantity_weighted_mean(
        [Decimal("-10"), Decimal("30")], [Decimal("100"), Decimal("300")]
    ) == Decimal("20")

    # Volume-weighted
    assert volume_weighted_mean(
        [Decimal("70"), Decimal("76")], [Decimal("200"), Decimal("600")]
    ) == Decimal("74.5")

    # Time-weighted (timedelta and numeric)
    assert time_weighted_mean(
        [Decimal("-5"), Decimal("15")], [timedelta(hours=1), timedelta(hours=3)]
    ) == Decimal("10")
    assert time_weighted_mean(
        [Decimal("-5"), Decimal("15")], [Decimal("1"), Decimal("3")]
    ) == Decimal("10")

    # Delivery-hour-weighted (e.g. DST 23h vs 25h delivery days!)
    assert delivery_hour_weighted_mean(
        [Decimal("40"), Decimal("64")], [Decimal("23"), Decimal("25")]
    ) == Decimal("52.5")


def test_geometric_mean_and_domain_validation():
    assert geometric_mean([Decimal("4"), Decimal("9")]) == Decimal("6")
    assert geometric_mean([Decimal("2"), Decimal("8"), Decimal("32")]) == Decimal("8")

    # Negative commodity prices MUST be rejected explicitly
    with pytest.raises(ValueError, match="negative"):
        geometric_mean([Decimal("-4"), Decimal("-9")])
    with pytest.raises(ValueError, match="negative"):
        geometric_mean([Decimal("-4"), Decimal("9")], domain_policy=GeometricDomainPolicy.ALLOW_ZERO)

    # Zero rejected under default STRICTLY_POSITIVE, allowed under ALLOW_ZERO
    with pytest.raises(ValueError, match="strictly positive"):
        geometric_mean([Decimal("0"), Decimal("9")])
    assert geometric_mean([Decimal("0"), Decimal("9")], domain_policy="allow_zero") == Decimal("0")


def test_median_and_trimmed_mean_with_negative_prices():
    assert median_price([Decimal("-30"), Decimal("10"), Decimal("50")]) == Decimal("10")
    even = [Decimal("-10"), Decimal("0"), Decimal("20"), Decimal("100")]
    assert median_price(even, rule=MedianRule.MIDPOINT) == Decimal("10")
    assert median_price(even, rule=MedianRule.LOWER) == Decimal("0")
    assert median_price(even, rule=MedianRule.UPPER) == Decimal("20")

    # Trimmed mean: drop lowest 1 and highest 1 from [-100, -10, 20, 50, 500] -> mean(-10, 20, 50) = 20
    assert trimmed_mean(
        [Decimal("-100"), Decimal("-10"), Decimal("20"), Decimal("50"), Decimal("500")],
        trim_rule=TrimRule.by_count(1),
    ) == Decimal("20")

    # Fraction-based trim: 20% of 5 = 1 from each tail
    assert trimmed_mean(
        [Decimal("-100"), Decimal("-10"), Decimal("20"), Decimal("50"), Decimal("500")],
        trim_rule=TrimRule.by_fraction(Decimal("0.2")),
    ) == Decimal("20")

    # Over-trimming rejected
    with pytest.raises(ValueError, match="leaving none"):
        trimmed_mean([Decimal("10"), Decimal("20")], trim_rule=TrimRule.by_count(1))


def test_calculate_settlement_average_window_filtering_rounding_and_bridges():
    window = SettlementPeriod(date(2026, 5, 1), date(2026, 6, 1), calendar_id="EPEX")
    conv = AveragingConvention(
        method=AveragingMethod.DELIVERY_HOUR_WEIGHTED_MEAN,
        window=window,
        require_window_dates=True,
        rounding_mode=RoundingMode.HALF_UP,
        decimal_places=2,
        currency="EUR",
        price_unit="EUR/MWh",
        benchmark_id="EPEX-DE-BASE",
    )
    obs = [
        # Outside window (excluded)
        AveragingObservation(Decimal("999"), observation_date=date(2026, 4, 30), delivery_hours=Decimal("24")),
        # Ineligible (excluded)
        AveragingObservation(Decimal("888"), observation_date=date(2026, 5, 2), delivery_hours=Decimal("24"), eligible=False),
        # Inside window (eligible, including negative power price!)
        AveragingObservation(Decimal("-12.50"), observation_date=date(2026, 5, 1), delivery_hours=Decimal("24")),
        AveragingObservation(Decimal("48.75"), observation_date=date(2026, 5, 3), delivery_hours=Decimal("24")),
        AveragingObservation(Decimal("61.00"), observation_date=date(2026, 5, 4), delivery_hours=Decimal("24")),
        # Boundary end date is excluded in half-open [start, end)
        AveragingObservation(Decimal("777"), observation_date=date(2026, 6, 1), delivery_hours=Decimal("24")),
    ]
    res = calculate_settlement_average(conv, obs)
    # (-12.50 + 48.75 + 61.00) / 3 = 97.25 / 3 = 32.416666... -> 32.42
    assert res.price == Decimal("32.42")
    assert res.observation_count == 3
    assert res.total_observations == 6
    assert res.excluded_count == 3
    assert res.total_weight == Decimal("72")

    price_rule = conv.to_price_rule()
    assert price_rule.rule_type == "weighted_average"
    assert price_rule.decimal_places == 2

    cash_ref = res.to_cash_reference_price()
    assert cash_ref.price == Decimal("32.42")
    assert cash_ref.method is CashReferenceMethod.WEIGHTED_AVERAGE
    assert cash_ref.metadata["averaging_method"] == "delivery_hour_weighted_mean"


def test_custom_aggregation_and_window_date_enforcement():
    res = calculate_settlement_average(
        AveragingMethod.CUSTOM_AGGREGATION,
        [
            AveragingObservation(Decimal("10")),
            AveragingObservation(Decimal("25")),
            AveragingObservation(Decimal("40")),
        ],
        custom_aggregator=lambda obs, params: max(o.price for o in obs) - params["discount"],
        parameters={"discount": Decimal("5")},
    )
    assert res.price == Decimal("35")
    assert res.method is AveragingMethod.CUSTOM_AGGREGATION

    conv = AveragingConvention(
        method=AveragingMethod.ARITHMETIC_MEAN,
        window=SettlementPeriod(date(2026, 5, 1), date(2026, 6, 1)),
        require_window_dates=True,
    )
    with pytest.raises(ValueError, match="observation_date is required"):
        calculate_settlement_average(conv, [AveragingObservation(Decimal("50"))])
