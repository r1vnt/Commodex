from decimal import Decimal as D
import pytest

from commodex.instruments.payoffs import vectorised as v
from commodex.instruments.payoffs.averaging import evaluate_asian_call_payoff
from commodex.instruments.payoffs.digital import evaluate_cash_or_nothing
from commodex.instruments.payoffs.enums import BoundaryTreatment
from commodex.instruments.payoffs.linear import evaluate_forward_payoff
from commodex.instruments.payoffs.vanilla import call_intrinsic, put_intrinsic

np = pytest.importorskip("numpy")
A = v.PayoffArray


def test_example_and_scalar_parity():
    prices = np.array([50., 60., 75., 90., 120.])
    np.testing.assert_array_equal(v.call_payoff(prices, 75, 1000), [0, 0, 0, 15000, 45000])
    prices = [-25, 0, 50, 75, 90]
    terms = dict(strike_price=D(75), quantity=D(12), currency="USD")
    for fn, scalar in [(v.call_payoff, call_intrinsic), (v.put_payoff, put_intrinsic)]:
        expected = [float(scalar(settlement_price=D(s), **terms).total) for s in prices]
        np.testing.assert_allclose(fn(prices, 75, 12), expected)
    forwards = [float(evaluate_forward_payoff(reference_price=D(s), **terms).value) for s in prices]
    np.testing.assert_allclose(v.linear_payoff(prices, 75, 12), forwards)
    strict = [float(evaluate_cash_or_nothing(settlement_price=D(s), strike_price=D(75),
                    payout_amount=D(10), currency="USD", boundary=BoundaryTreatment.STRICT).value)
              for s in prices]
    np.testing.assert_array_equal(v.digital_payoff(prices, 75, 10), strict)
    adjacent = [np.nextafter(75., 0.), 75., np.nextafter(75., 100.)]
    np.testing.assert_array_equal(v.digital_payoff(adjacent, 75, comparison="ge"), [0, 1, 1])


def test_named_dimensions():
    s = A([[20, 10], [30, 40]], ("scenario", "underlying"))
    w = A([1, -1], "underlying")
    np.testing.assert_array_equal(v.basket_payoff(s, w), [10, -10])
    np.testing.assert_array_equal(v.linear_payoff(s, A([2, 3], "scenario")), [[18, 8], [27, 37]])
    np.testing.assert_array_equal(v.linear_payoff(s, A([2, 3], "underlying")), [[18, 7], [28, 37]])
    with pytest.raises(ValueError):
        v.call_payoff(s, [20, 30])
    with pytest.raises(ValueError):
        v.call_payoff([1, 2], w)
    with pytest.raises(ValueError):
        v.basket_payoff(s, A([1], "underlying"))
    with pytest.raises(ValueError):
        A([[1]], ("time", "time"))
    with pytest.raises(ValueError):
        A([1, 2], ("scenario", "instrument"))
    with pytest.raises(ValueError):
        A([1, 2], "scenario", missing_mask=[True])
    np.testing.assert_array_equal(v.spread_payoff(s.select("underlying", 0), s.select("underlying", 1),
                                                   right="call"), [10, 0])
    legs = A(np.stack([s.values, s.values*2], axis=-1), ("instrument", "scenario", "leg"))
    result = v.composite_payoff(legs, A([-1, 1], "leg"))
    assert result.axes == ("instrument", "scenario")
    np.testing.assert_array_equal(result, s.values)


def test_paths():
    paths = np.array([[80, 90, 100], [120, 80, 90], [50, 60, 75]])
    expected = [float(evaluate_asian_call_payoff(observations=[D(int(v)) for v in row],
                      strike_price=D(85), quantity=D(10), currency="USD").value) for row in paths]
    np.testing.assert_allclose(v.asian_payoff(paths, 85, 10), expected)
    np.testing.assert_allclose(v.asian_payoff(paths, 85, weights=A([1, 0, 1], "time")), [5, 20, 0])
    assert v.asian_payoff(paths, 85, weights=A([0, 0, 0], "time")).invalid_mask.all()
    np.testing.assert_array_equal(v.lookback_payoff(paths, 80), [20, 40, 0])
    np.testing.assert_array_equal(v.lookback_payoff(paths), [20, 10, 25])
    np.testing.assert_array_equal(v.barrier_payoff(paths, 80, 100), [0, 0, 0])
    np.testing.assert_array_equal(v.barrier_payoff(paths, 80, 100, inclusive=False), [20, 0, 0])
    np.testing.assert_array_equal(v.barrier_payoff(paths, 80, 100, knock="in"), [20, 10, 0])
    multi = A(np.stack([paths, paths+1], axis=-1), ("scenario", "time", "underlying"))
    assert v.asian_payoff(multi, 80).axes == ("scenario", "underlying")


def test_masks_state_and_diagnostics():
    data = A([10, 20, np.inf, 1e308, 10], "scenario", missing_mask=[False, True, False, False, False])
    quantity = A([1, 1, 1, 10, -1], "scenario")
    result = v.call_payoff(data, 2, quantity)
    assert result.diagnostics() == dict(missing=(1, (1,)), nonfinite=(1, (2,)),
                                        overflow=(1, (3,)), domain=(1, (4,)))
    assert result.values[0] == 8 and np.isnan(result.values[1:]).all()
    with pytest.raises(ValueError):
        v.evaluate_vectorised(v.call_payoff, data, 2, errors="raise")
    gate = A([1, 0, np.nan], "scenario")
    out = v.conditional_payoff(gate, A([5, np.nan, 3], "scenario"), 1)
    np.testing.assert_equal(out.values, [5, 1, np.nan])
    moves = A([[20, -2], [-2, 20], [np.nan, 1]], ("scenario", "time"))
    state = v.accumulate_state(moves, initial=3, floor=0, cap=10)
    np.testing.assert_equal(state.values, [8, 10, np.nan])
    assert state.missing_mask.tolist() == [False, False, True]


def test_chunked_parallel_axis_order():
    paths = A([[10, 20, 30, 40, 50], [20, 30, 40, 50, np.nan]], ("time", "scenario"))
    strikes = A([5, 6, 7, 8, 9], "scenario")
    full = v.evaluate_vectorised(v.asian_payoff, paths, strikes)
    chunks = list(v.iter_vectorised(v.asian_payoff, paths, strikes, workers=2, chunk_size=2))
    assert [c.start for c in chunks] == [0, 2, 4]
    np.testing.assert_equal(np.concatenate([c.result.values for c in chunks]), full.values)
    assert chunks[-1].diagnostics()["missing"] == (1, (4,))
    assert isinstance(v.NumPyPayoffBackend(), v.VectorisedBackend)
    with pytest.raises(ValueError):
        list(v.iter_vectorised(v.call_payoff, strikes, A([2, 3], "scenario"), chunk_size=2))


def test_slice_before_conversion_and_custom_backend():
    source = np.arange(77).reshape(7, 11)
    mask = np.zeros(source.shape, dtype=bool)
    mask[1, 8] = True
    calls = []

    class Backend:
        def evaluate(self, kernel, primary, *args, **terms):
            calls.append(primary.shape)
            return kernel(primary, *args, **terms)

    blocks = list(v.iter_vectorised(v.stateful_payoff, source, axes=("time", "scenario"),
                                    missing_mask=mask, backend=Backend(), chunk_size=4, cap=100))
    assert calls == [(7, 4), (7, 4), (7, 3)]
    assert blocks[-1].diagnostics() == {"missing": (1, (8,))}
    full = v.stateful_payoff(A(source, ("time", "scenario"), missing_mask=mask), cap=100)
    np.testing.assert_equal(np.concatenate([c.result.values for c in blocks]), full.values)
    np.testing.assert_array_equal(v.conditional_payoff([True, False], 100, -5), [100, -5])
