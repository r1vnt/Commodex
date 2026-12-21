"""Comprehensive unit tests for Section 5 — Mathematical Primitives & Dimensional Algebra."""

from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.conventions.enums import RoundingMode
from commodex.instruments.payoffs.context import (
    PayoffParameters,
    create_realised_context,
)
from commodex.instruments.payoffs.primitives import (
    ONE,
    ZERO,
    Absolute,
    Add,
    And,
    BooleanValue,
    Cap,
    Clamp,
    Compare,
    ComparisonOp,
    Conditional,
    Constant,
    CumulativeMax,
    CumulativeMin,
    CumulativeProduct,
    CumulativeSum,
    DimensionalError,
    DimensionalValue,
    Divide,
    Exponential,
    Floor,
    Indicator,
    Maximum,
    Minimum,
    Multiply,
    NaturalLog,
    Negate,
    NegativePart,
    Not,
    Or,
    Piecewise,
    PiecewiseBranch,
    PositivePart,
    Power,
    PrimitiveDomainError,
    PrimitiveEvaluationError,
    Product,
    Round,
    SquareRoot,
    Subtract,
    Summation,
    Variable,
    Xor,
    abs_value,
    add,
    align_compatible_pair,
    are_units_compatible,
    cap,
    clamp,
    compare,
    conditional,
    constant,
    convert_dimensional_value,
    cumulative_max,
    cumulative_min,
    cumulative_product,
    cumulative_sum,
    divide,
    eq,
    exp,
    floor,
    ge,
    gt,
    indicator,
    is_dimensionless_unit,
    le,
    ln,
    logical_and,
    logical_not,
    logical_or,
    logical_xor,
    lt,
    maximum,
    minimum,
    multiply,
    ne,
    negate,
    negative_part,
    piecewise,
    positive_part,
    power,
    product,
    round_value,
    sqrt,
    subtract,
    summation,
    validate_primitive,
    variable,
)


ALL_SUBMODULES = (
    "types",
    "constants",
    "variables",
    "arithmetic",
    "powers",
    "logarithms",
    "exponentials",
    "extrema",
    "positive_part",
    "negative_part",
    "absolute",
    "indicators",
    "comparisons",
    "logical",
    "conditional",
    "piecewise",
    "clipping",
    "aggregation",
    "cumulative",
    "rounding",
    "dimensional",
    "validation",
)


def test_all_23_primitive_modules_importable() -> None:
    root = importlib.import_module("commodex.instruments.payoffs.primitives")
    assert root is not None
    for name in ALL_SUBMODULES:
        mod = importlib.import_module(f"commodex.instruments.payoffs.primitives.{name}")
        assert mod is not None


# ---------------------------------------------------------------------------
# Section 5.3 — Dimensional mathematics (CRITICAL)
# ---------------------------------------------------------------------------


def test_dimensional_usd_per_bbl_times_bbl_yields_usd() -> None:
    price = DimensionalValue(Decimal("82.50"), "USD/bbl")
    qty = DimensionalValue(Decimal("1000"), "bbl")
    res = multiply(price, qty)
    assert res.value == Decimal("82500.00")
    assert res.unit == "USD"


def test_dimensional_eur_per_mwh_times_mwh_yields_eur() -> None:
    price = DimensionalValue(Decimal("55.25"), "EUR/MWh")
    energy = DimensionalValue(Decimal("24"), "MWh")
    res = multiply(price, energy)
    assert res.value == Decimal("1326.00")
    assert res.unit == "EUR"


def test_dimensional_mw_times_hours_yields_mwh() -> None:
    rate = DimensionalValue(Decimal("10"), "MW")
    duration = DimensionalValue(Decimal("5"), "hours")
    res = multiply(rate, duration)
    assert res.value == Decimal("50")
    assert res.unit == "MWh"

    kw_res = multiply(DimensionalValue(Decimal("250"), "kW"), DimensionalValue(Decimal("4"), "hours"))
    assert kw_res.value == Decimal("1000")
    assert kw_res.unit == "kWh"


def test_dimensional_compatible_addition_and_conversion() -> None:
    a = DimensionalValue(Decimal("900"), "USD/tonne")
    b = DimensionalValue(Decimal("100"), "USD/tonne")
    res = add(a, b)
    assert res.value == Decimal("1000")
    assert res.unit == "USD/tonne"

    # Compatible mass-denominated prices: 1 USD/kg == 1000 USD/tonne
    c = DimensionalValue(Decimal("1"), "USD/kg")
    res2 = add(a, c)
    assert res2.value == Decimal("1900")
    assert res2.unit == "USD/tonne"


def test_dimensional_incompatible_addition_rejected() -> None:
    oil = DimensionalValue(Decimal("80"), "USD/bbl")
    power_eur = DimensionalValue(Decimal("50"), "EUR/MWh")
    with pytest.raises(DimensionalError):
        add(oil, power_eur)

    # Different currencies with same physical denominator must ALSO be rejected
    oil_eur = DimensionalValue(Decimal("75"), "EUR/bbl")
    with pytest.raises(DimensionalError):
        add(oil, oil_eur)

    with pytest.raises(DimensionalError):
        subtract(oil, power_eur)


def test_dimensional_compatible_division_reduces_to_dimensionless() -> None:
    p1 = DimensionalValue(Decimal("1000"), "USD/tonne")
    p2 = DimensionalValue(Decimal("500"), "USD/tonne")
    ratio = divide(p1, p2)
    assert ratio.value == Decimal("2")
    assert ratio.unit == "1"
    assert ratio.is_dimensionless

    # USD/tonne / USD/kg -> 1000 USD/tonne / 1 USD/kg == 1 (dimensionless)
    p_kg = DimensionalValue(Decimal("1"), "USD/kg")
    ratio_conv = divide(p1, p_kg)
    assert ratio_conv.value == Decimal("1")
    assert ratio_conv.unit == "1"
    assert ratio_conv.is_dimensionless


def test_transcendental_rejects_dimensional_quantities() -> None:
    oil = DimensionalValue(Decimal("80"), "USD/bbl")
    with pytest.raises(DimensionalError):
        exp(oil)
    with pytest.raises(DimensionalError):
        ln(oil)

    # Normalised ratio IS dimensionless and succeeds
    strike = DimensionalValue(Decimal("80"), "USD/bbl")
    ratio = divide(oil, strike)
    assert ln(ratio).value == Decimal("0")
    assert exp(ln(ratio)).value == Decimal("1")


def test_dimensional_helpers() -> None:
    assert is_dimensionless_unit("1")
    assert not is_dimensionless_unit("USD/bbl")
    assert are_units_compatible("USD/tonne", "USD/kg")
    assert not are_units_compatible("USD/bbl", "EUR/MWh")
    converted = convert_dimensional_value(DimensionalValue(Decimal("1"), "USD/kg"), "USD/tonne")
    assert converted.value == Decimal("1000")
    assert converted.unit == "USD/tonne"
    left, right = align_compatible_pair(
        DimensionalValue(Decimal("500"), "USD/tonne"),
        DimensionalValue(Decimal("1"), "USD/kg"),
    )
    assert left.unit == right.unit == "USD/tonne"
    assert right.value == Decimal("1000")


# ---------------------------------------------------------------------------
# Section 5.2 — All 22 mathematical primitives (functional + composable AST)
# ---------------------------------------------------------------------------


def test_arithmetic_and_operator_overloading() -> None:
    x = variable("x", expected_unit="USD/bbl")
    y = variable("y", expected_unit="USD/bbl")
    q = variable("q", expected_unit="bbl")

    expr = ((x - y) * q) + constant(Decimal("500"), "USD")
    env = {
        "x": DimensionalValue(Decimal("90"), "USD/bbl"),
        "y": DimensionalValue(Decimal("80"), "USD/bbl"),
        "q": DimensionalValue(Decimal("100"), "bbl"),
    }
    res = expr.evaluate(env)
    assert res == DimensionalValue(Decimal("1500"), "USD")
    assert expr.required_variables() == frozenset({"x", "y", "q"})
    assert "x[USD/bbl]" in expr.to_symbolic()
    assert len(expr.fingerprint()) == 64

    assert negate(DimensionalValue(Decimal("12"), "USD")) == DimensionalValue(Decimal("-12"), "USD")
    assert Negate(Constant(DimensionalValue(Decimal("5"), "EUR"))).evaluate() == DimensionalValue(Decimal("-5"), "EUR")
    assert (-Constant(DimensionalValue(Decimal("5"), "EUR"))).evaluate() == DimensionalValue(Decimal("-5"), "EUR")
    assert ZERO.evaluate() == DimensionalValue(Decimal("0"), "1")
    assert ONE.evaluate() == DimensionalValue(Decimal("1"), "1")


def test_powers_sqrt_ln_exp() -> None:
    assert power(Decimal("2"), Decimal("3")) == DimensionalValue(Decimal("8"), "1")
    assert sqrt(Decimal("9")) == DimensionalValue(Decimal("3"), "1")
    assert Power(Constant(DimensionalValue(Decimal("3"), "1")), Constant(DimensionalValue(Decimal("2"), "1"))).evaluate() == DimensionalValue(Decimal("9"), "1")
    assert SquareRoot(Constant(DimensionalValue(Decimal("16"), "1"))).evaluate() == DimensionalValue(Decimal("4"), "1")

    # Dimensional integer power & exact square root back
    sq_price = power(DimensionalValue(Decimal("5"), "USD"), Decimal("2"))
    root_price = sqrt(sq_price)
    assert root_price == DimensionalValue(Decimal("5"), "USD")

    # ln and exp round-trip
    val = exp(Decimal("0"))
    assert val == DimensionalValue(Decimal("1"), "1")
    assert ln(Decimal("1")) == DimensionalValue(Decimal("0"), "1")
    node = Exponential(NaturalLog(Constant(DimensionalValue(Decimal("5"), "1"))))
    assert abs(node.evaluate().value - Decimal("5")) < Decimal("1e-25")


def test_extrema_parts_and_absolute() -> None:
    a = DimensionalValue(Decimal("80"), "USD/bbl")
    b = DimensionalValue(Decimal("95"), "USD/bbl")
    c = DimensionalValue(Decimal("70"), "USD/bbl")
    assert maximum(a, b, c) == b
    assert minimum(a, b, c) == c
    assert Maximum((Constant(a), Constant(b), Constant(c))).evaluate() == b
    assert Minimum((Constant(a), Constant(b), Constant(c))).evaluate() == c

    pos = DimensionalValue(Decimal("15"), "USD")
    neg = DimensionalValue(Decimal("-15"), "USD")
    assert positive_part(pos) == pos
    assert positive_part(neg) == DimensionalValue(Decimal("0"), "USD")
    assert PositivePart(Constant(neg)).evaluate() == DimensionalValue(Decimal("0"), "USD")

    assert negative_part(pos) == DimensionalValue(Decimal("0"), "USD")
    assert negative_part(neg) == DimensionalValue(Decimal("15"), "USD")
    assert NegativePart(Constant(neg)).evaluate() == DimensionalValue(Decimal("15"), "USD")

    assert abs_value(neg) == pos
    assert abs_value(pos) == pos
    assert Absolute(Constant(neg)).evaluate() == pos


def test_comparisons_logical_and_indicator() -> None:
    a = DimensionalValue(Decimal("1000"), "USD/tonne")
    b = DimensionalValue(Decimal("1"), "USD/kg")  # equal after unit alignment!
    c = DimensionalValue(Decimal("1200"), "USD/tonne")

    assert eq(a, b) == BooleanValue(True)
    assert ne(a, c) == BooleanValue(True)
    assert lt(a, c) == BooleanValue(True)
    assert le(a, b) == BooleanValue(True)
    assert gt(c, a) == BooleanValue(True)
    assert ge(b, a) == BooleanValue(True)
    assert compare(a, ComparisonOp.EQ, b) == BooleanValue(True)

    with pytest.raises(DimensionalError):
        lt(DimensionalValue(Decimal("80"), "USD/bbl"), DimensionalValue(Decimal("50"), "EUR/MWh"))

    assert logical_and(True, BooleanValue(True)) == BooleanValue(True)
    assert logical_and(True, False) == BooleanValue(False)
    assert logical_or(False, True) == BooleanValue(True)
    assert logical_not(False) == BooleanValue(True)
    assert logical_xor(True, False) == BooleanValue(True)
    assert logical_xor(True, True) == BooleanValue(False)

    assert indicator(True) == DimensionalValue(Decimal("1"), "1")
    assert indicator(False) == DimensionalValue(Decimal("0"), "1")

    s = variable("S", expected_unit="USD/bbl")
    k = constant(Decimal("80"), "USD/bbl")
    barrier = constant(Decimal("100"), "USD/bbl")
    cond_node = And(
        (
            Compare(s, ComparisonOp.GT, k),
            Not(Compare(s, ComparisonOp.GE, barrier)),
        )
    )
    ind_node = Indicator(cond_node)
    assert ind_node.evaluate({"S": DimensionalValue(Decimal("90"), "USD/bbl")}) == DimensionalValue(Decimal("1"), "1")
    assert ind_node.evaluate({"S": DimensionalValue(Decimal("105"), "USD/bbl")}) == DimensionalValue(Decimal("0"), "1")
    assert Or((Compare(s, ComparisonOp.LT, k), Compare(s, ComparisonOp.GE, barrier))).evaluate(
        {"S": DimensionalValue(Decimal("105"), "USD/bbl")}
    ) == BooleanValue(True)
    assert Xor(Compare(s, ComparisonOp.GT, k), Compare(s, ComparisonOp.GE, barrier)).evaluate(
        {"S": DimensionalValue(Decimal("90"), "USD/bbl")}
    ) == BooleanValue(True)


def test_conditional_piecewise_and_clipping() -> None:
    hi = DimensionalValue(Decimal("100"), "USD")
    lo = DimensionalValue(Decimal("0"), "USD")
    assert conditional(True, hi, lo) == hi
    assert conditional(False, hi, lo) == lo

    s = variable("S", expected_unit="USD/bbl")
    cond_expr = Conditional(
        condition=Compare(s, ComparisonOp.GE, constant(Decimal("80"), "USD/bbl")),
        if_true=constant(Decimal("1000"), "USD"),
        if_false=constant(Decimal("0"), "USD"),
    )
    assert cond_expr.evaluate({"S": DimensionalValue(Decimal("85"), "USD/bbl")}) == DimensionalValue(Decimal("1000"), "USD")
    assert cond_expr.evaluate({"S": DimensionalValue(Decimal("75"), "USD/bbl")}) == DimensionalValue(Decimal("0"), "USD")

    # Piecewise tiers
    assert piecewise([(False, Decimal("1")), (True, Decimal("2"))], default=Decimal("3")) == DimensionalValue(Decimal("2"), "1")
    pw = Piecewise(
        branches=(
            PiecewiseBranch(Compare(s, ComparisonOp.LT, constant(Decimal("60"), "USD/bbl")), constant(Decimal("0"), "USD"), label="low"),
            PiecewiseBranch(Compare(s, ComparisonOp.LT, constant(Decimal("80"), "USD/bbl")), constant(Decimal("500"), "USD"), label="mid"),
        ),
        default=constant(Decimal("1000"), "USD"),
    )
    assert pw.evaluate({"S": DimensionalValue(Decimal("50"), "USD/bbl")}) == DimensionalValue(Decimal("0"), "USD")
    assert pw.evaluate({"S": DimensionalValue(Decimal("70"), "USD/bbl")}) == DimensionalValue(Decimal("500"), "USD")
    assert pw.evaluate({"S": DimensionalValue(Decimal("90"), "USD/bbl")}) == DimensionalValue(Decimal("1000"), "USD")

    # Cap, Floor, Clamp
    x = DimensionalValue(Decimal("120"), "USD/MWh")
    assert cap(x, DimensionalValue(Decimal("100"), "USD/MWh")) == DimensionalValue(Decimal("100"), "USD/MWh")
    assert floor(DimensionalValue(Decimal("20"), "USD/MWh"), DimensionalValue(Decimal("40"), "USD/MWh")) == DimensionalValue(Decimal("40"), "USD/MWh")
    assert clamp(x, DimensionalValue(Decimal("40"), "USD/MWh"), DimensionalValue(Decimal("100"), "USD/MWh")) == DimensionalValue(Decimal("100"), "USD/MWh")

    clamp_node = Clamp(
        variable("P", expected_unit="USD/MWh"),
        constant(Decimal("40"), "USD/MWh"),
        constant(Decimal("100"), "USD/MWh"),
    )
    assert clamp_node.evaluate({"P": DimensionalValue(Decimal("25"), "USD/MWh")}) == DimensionalValue(Decimal("40"), "USD/MWh")
    assert clamp_node.evaluate({"P": DimensionalValue(Decimal("65"), "USD/MWh")}) == DimensionalValue(Decimal("65"), "USD/MWh")
    assert Cap(variable("P", expected_unit="USD/MWh"), constant(Decimal("80"), "USD/MWh")).evaluate(
        {"P": DimensionalValue(Decimal("95"), "USD/MWh")}
    ) == DimensionalValue(Decimal("80"), "USD/MWh")
    assert Floor(variable("P", expected_unit="USD/MWh"), constant(Decimal("50"), "USD/MWh")).evaluate(
        {"P": DimensionalValue(Decimal("35"), "USD/MWh")}
    ) == DimensionalValue(Decimal("50"), "USD/MWh")


def test_aggregation_and_cumulative_primitives() -> None:
    vals = [
        DimensionalValue(Decimal("10"), "MWh"),
        DimensionalValue(Decimal("25"), "MWh"),
        DimensionalValue(Decimal("15"), "MWh"),
    ]
    assert summation(vals) == DimensionalValue(Decimal("50"), "MWh")
    assert Summation(tuple(Constant(v) for v in vals)).evaluate() == DimensionalValue(Decimal("50"), "MWh")

    # Product across dimensional values: (USD/MWh) * (MW) * (hours) -> USD!
    p_vals = [
        DimensionalValue(Decimal("50"), "USD/MWh"),
        DimensionalValue(Decimal("10"), "MW"),
        DimensionalValue(Decimal("4"), "hours"),
    ]
    assert product(p_vals) == DimensionalValue(Decimal("2000"), "USD")
    assert Product(tuple(Constant(v) for v in p_vals)).evaluate() == DimensionalValue(Decimal("2000"), "USD")

    # Cumulative operations
    cs = cumulative_sum(vals)
    assert [v.value for v in cs] == [Decimal("10"), Decimal("35"), Decimal("50")]
    assert all(v.unit == "MWh" for v in cs)
    assert CumulativeSum(tuple(Constant(v) for v in vals)).evaluate() == cs

    cp = cumulative_product([Decimal("2"), Decimal("3"), Decimal("4")])
    assert [v.value for v in cp] == [Decimal("2"), Decimal("6"), Decimal("24")]
    assert CumulativeProduct((Constant(DimensionalValue(Decimal("2"))), Constant(DimensionalValue(Decimal("3"))))).evaluate() == (
        DimensionalValue(Decimal("2"), "1"),
        DimensionalValue(Decimal("6"), "1"),
    )

    cmax = cumulative_max(vals)
    assert [v.value for v in cmax] == [Decimal("10"), Decimal("25"), Decimal("25")]
    assert CumulativeMax(tuple(Constant(v) for v in vals)).evaluate() == cmax

    cmin = cumulative_min(vals)
    assert [v.value for v in cmin] == [Decimal("10"), Decimal("10"), Decimal("10")]
    assert CumulativeMin(tuple(Constant(v) for v in vals)).evaluate() == cmin


def test_rounding_reuses_core_rounding_mode_and_preserves_units() -> None:
    val = DimensionalValue(Decimal("12.345"), "USD/bbl")
    assert round_value(val, decimals=2, rounding_mode=RoundingMode.HALF_UP) == DimensionalValue(Decimal("12.35"), "USD/bbl")
    assert round_value(val, decimals=2, rounding_mode=RoundingMode.HALF_EVEN) == DimensionalValue(Decimal("12.34"), "USD/bbl")
    assert round_value(val, decimals=2, rounding_mode=RoundingMode.FLOOR) == DimensionalValue(Decimal("12.34"), "USD/bbl")
    assert round_value(val, decimals=2, rounding_mode=RoundingMode.CEILING) == DimensionalValue(Decimal("12.35"), "USD/bbl")

    node = Round(Constant(val), decimals=2, rounding_mode=RoundingMode.HALF_UP)
    assert node.evaluate() == DimensionalValue(Decimal("12.35"), "USD/bbl")


# ---------------------------------------------------------------------------
# End-to-end commodity payoff & PayoffContext integration
# ---------------------------------------------------------------------------


def test_capped_crude_call_option_with_payoff_context() -> None:
    """Compose min(max(S - K, 0), cap_limit) * Q and evaluate directly against PayoffContext."""
    s = variable("S", expected_unit="USD/bbl")
    k = variable("K", expected_unit="USD/bbl")
    cap_lim = variable("cap", expected_unit="USD/bbl")
    qty = variable("Q", expected_unit="bbl")

    payoff_tree = Round(Cap(PositivePart(s - k), cap_lim) * qty, decimals=2, rounding_mode=RoundingMode.HALF_EVEN)

    now = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)
    ctx = create_realised_context(
        effective_at=now,
        knowledge_time=now,
        realised_observations={"S": DimensionalValue(Decimal("96.25"), "USD/bbl")},
        contractual_parameters=PayoffParameters(
            values={
                "K": DimensionalValue(Decimal("80.00"), "USD/bbl"),
                "cap": DimensionalValue(Decimal("15.00"), "USD/bbl"),
                "Q": DimensionalValue(Decimal("1000"), "bbl"),
            }
        ),
    )

    result = payoff_tree.evaluate(ctx)
    # S - K = 16.25 USD/bbl, capped at 15.00 USD/bbl * 1000 bbl = 15000.00 USD
    assert result == DimensionalValue(Decimal("15000.00"), "USD")
    assert payoff_tree.required_variables() == frozenset({"S", "K", "cap", "Q"})


# ---------------------------------------------------------------------------
# Domain errors, type safety & static AST validation
# ---------------------------------------------------------------------------


def test_domain_and_type_errors() -> None:
    with pytest.raises(TypeError):
        DimensionalValue(1.5, "USD")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        DimensionalValue(True, "1")  # type: ignore[arg-type]
    with pytest.raises(PrimitiveDomainError):
        DimensionalValue(Decimal("NaN"), "1")
    with pytest.raises(PrimitiveDomainError):
        divide(Decimal("10"), Decimal("0"))
    with pytest.raises(PrimitiveDomainError):
        ln(Decimal("0"))
    with pytest.raises(PrimitiveDomainError):
        ln(Decimal("-5"))
    with pytest.raises(PrimitiveDomainError):
        sqrt(Decimal("-4"))
    with pytest.raises(PrimitiveDomainError):
        power(Decimal("0"), Decimal("-1"))
    with pytest.raises(PrimitiveDomainError):
        clamp(Decimal("5"), Decimal("10"), Decimal("2"))
    with pytest.raises(PrimitiveDomainError):
        summation([])
    with pytest.raises(PrimitiveDomainError):
        product([])
    with pytest.raises(PrimitiveDomainError):
        piecewise([(False, Decimal("1"))])
    with pytest.raises(PrimitiveEvaluationError):
        variable("missing").evaluate({})


def test_static_ast_validation() -> None:
    # Valid parameterized tree passes
    good = PositivePart(variable("S", "USD/bbl") - constant(Decimal("80"), "USD/bbl")) * variable("Q", "bbl")
    report_good = validate_primitive(good)
    assert report_good.is_valid
    assert report_good.issues == ()
    assert report_good.required_variables == frozenset({"S", "Q"})
    assert report_good.node_count > 0

    # Static dimensional mismatch caught
    bad_dim = Add(constant(Decimal("80"), "USD/bbl"), constant(Decimal("50"), "EUR/MWh"))
    report_dim = validate_primitive(bad_dim)
    assert not report_dim.is_valid
    assert report_dim.issues[0].code == "STATIC_DIMENSIONAL_ERROR"

    # Static transcendental on dimensional value caught
    bad_ln = NaturalLog(constant(Decimal("80"), "USD/bbl"))
    report_ln = validate_primitive(bad_ln)
    assert not report_ln.is_valid
    assert report_ln.issues[0].code == "STATIC_DIMENSIONAL_ERROR"

    # Static domain error caught (division by zero)
    bad_div = Divide(constant(Decimal("10"), "USD"), constant(Decimal("0"), "1"))
    report_div = validate_primitive(bad_div)
    assert not report_div.is_valid
    assert report_div.issues[0].code == "STATIC_DOMAIN_ERROR"
