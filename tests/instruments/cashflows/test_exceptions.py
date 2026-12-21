from datetime import date
import pytest

from commodex.core.conventions import exceptions as core
from commodex.instruments.cashflows import CashFlow, CashFlowAmount, CashFlowType, exceptions as cf
from commodex.instruments.cashflows.direction import sign_for_direction
from commodex.instruments.cashflows.serialisation import cashflow_from_json
from commodex.instruments.cashflows.validation import validate_cashflows
from commodex.instruments.lifecycle.exceptions import InvalidStateTransitionError
from commodex.instruments.observables.exceptions import MissingObservationError
from commodex.instruments.payoffs.exceptions import PayoffCurrencyError


@pytest.mark.parametrize("name", cf.__all__)
def test_shared_diagnostics(name):
    cause = LookupError("source failure")
    exc = getattr(cf, name)("invalid", cashflow_id="CF", context={"api_key": "sensitive"}, cause=cause)
    assert isinstance(exc, cf.CashFlowError) and isinstance(exc, core.CommodexError)
    assert exc.__cause__ is cause
    assert exc.to_dict()["cashflow_id"] == "CF"
    assert "sensitive" not in str(exc.to_dict())


def test_compatible_parents():
    assert issubclass(cf.InvalidAccrualPeriodError, core.InvalidAccrualPeriodError)
    assert issubclass(cf.MissingObservationError, MissingObservationError)
    assert issubclass(cf.CurrencyMismatchError, PayoffCurrencyError)
    assert issubclass(cf.InvalidStateTransitionError, InvalidStateTransitionError)
    assert issubclass(cf.MissingSettlementDataError, core.MissingSettlementInputError)
    assert issubclass(cf.MissingPaymentConventionError, core.ConventionNotFoundError)


def test_typed_failures():
    with pytest.raises(cf.InvalidCashFlowDirectionError) as caught:
        sign_for_direction("unknown")
    assert isinstance(caught.value.__cause__, ValueError)
    with pytest.raises(cf.CashFlowSerialisationError) as malformed:
        cashflow_from_json("{")
    assert malformed.value.__cause__ is not None
    with pytest.raises(cf.InvalidCashFlowAmountError):
        CashFlowAmount.known(-1, "USD")
    args = dict(cashflow_id="CF", instrument_id="swap", cashflow_type=CashFlowType.SWAP_SETTLEMENT,
                amount=CashFlowAmount.known(1, "USD"), currency="USD", direction="receive",
                payment_date=date(2027, 1, 1))
    with pytest.raises(cf.InvalidAccrualPeriodError):
        CashFlow(**args, accrual_start=date(2027, 1, 2), accrual_end=date(2027, 1, 1))
    flow = CashFlow(**args)
    with pytest.raises(cf.DuplicateCashFlowError):
        validate_cashflows([flow, flow]).raise_if_invalid()


def test_transition_and_fx_errors():
    from commodex.instruments.cashflows.enums import CalculationStatus, PaymentStatus
    from commodex.instruments.cashflows.status import CashFlowState
    from commodex.instruments.cashflows.money import Money

    state = CashFlowState(calculation_status=CalculationStatus.UNRESOLVED)
    with pytest.raises(cf.InvalidStateTransitionError) as caught:
        state.with_payment(PaymentStatus.PAID)
    assert isinstance(caught.value.__cause__, cf.InvalidCashFlowStatusError)
    with pytest.raises(cf.InvalidFXConversionError):
        Money(1, "USD").convert("EUR", fx_rate=1, rate_pair="GBP/JPY")
