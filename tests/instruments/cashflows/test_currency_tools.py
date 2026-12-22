"""Tests for FX fixing pools, triangulation, batch conversion, multi-currency views and settlement currency."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.units.currencies import FXFixing
from commodex.instruments.cashflows import (
    CashFlow,
    CashFlowDirection,
    CashFlowStatus,
    CashFlowType,
    KnownAmount,
    PartyReference,
    UnresolvedAmount,
)
from commodex.instruments.cashflows.currency import (
    ContractualFixedFXRate,
    ConversionDateRule,
    ConversionPolicy,
    CurrencyRole,
    FXFixingPool,
    FXFixingRequirement,
    FXRateBasis,
    MultiCurrencyProfile,
    SettlementCurrencySource,
    check_triangular_consistency,
    conversion_date_for,
    convert_cashflows,
    convert_to_settlement_currency,
    cross_rate,
    cross_rate_matrix,
    currencies_of,
    currency_exposure,
    find_conversion_path,
    path_rate,
    pending_fixings,
    require_single_currency,
    requirements_for,
    resolve_settlement_currency,
    split_by_currency,
    value_in_reporting_currency,
)
from commodex.instruments.cashflows.exceptions import (
    CashFlowValidationError,
    CurrencyMismatchError,
    InvalidFXConversionError,
)

DAY = date(2026, 7, 15)
STAMP = datetime(2026, 7, 15, 16, 0, tzinfo=timezone.utc)
BANK = PartyReference(party_id="BANK")
DESK = PartyReference(party_id="DESK")


def fx(base: str, quote: str, rate: str, *, source: str = "WMR", stamp: datetime = STAMP) -> FXFixing:
    return FXFixing(
        base=base, quote=quote, rate=Decimal(rate), source=source, timestamp=stamp,
        tenor="spot", methodology="closing",
    )


def cf(cid: str, value: str | None, ccy: str, *, pay: date | None = DAY, receive: bool = True, **kw) -> CashFlow:
    amount = KnownAmount(value=Decimal(value), currency=ccy) if value is not None else UnresolvedAmount(currency=ccy)
    return CashFlow(
        cashflow_id=cid,
        instrument_id="INST",
        cashflow_type=CashFlowType.FINAL_SETTLEMENT,
        amount=amount,
        currency=ccy,
        direction=CashFlowDirection.RECEIVE if receive else CashFlowDirection.PAY,
        payment_date=pay,
        payer=BANK if receive else DESK,
        receiver=DESK if receive else BANK,
        **kw,
    )


def req(src: str, dst: str, **kw) -> FXFixingRequirement:
    return FXFixingRequirement(source_currency=src, target_currency=dst, conversion_date=DAY, **kw)


class TestTriangulation:
    def test_paths_and_rates(self) -> None:
        fixings = [fx("EUR", "USD", "1.10"), fx("USD", "JPY", "150")]
        assert find_conversion_path(fixings, "USD", "USD") == ()
        [leg] = find_conversion_path(fixings, "USD", "EUR")
        assert leg.inverted
        path = find_conversion_path(fixings, "EUR", "JPY")
        assert [str(leg.to_currency) for leg in path] == ["USD", "JPY"]
        assert path_rate(path) == Decimal("165.00")
        assert find_conversion_path(fixings, "EUR", "JPY", max_legs=1, required=False) is None
        assert find_conversion_path(fixings, "EUR", "USD", allow_inverse=False) is not None
        with pytest.raises(InvalidFXConversionError):
            find_conversion_path(fixings, "EUR", "GBP")
        with pytest.raises(InvalidFXConversionError):
            find_conversion_path(fixings, "EUR", "JPY", pivot="GBP")

    def test_cross_rates(self) -> None:
        fixings = [fx("EUR", "USD", "1.25"), fx("GBP", "USD", "1.50")]
        rate = cross_rate(fixings, "GBP", "EUR")
        assert rate.rate == Decimal("1.2") and rate.sources == ("WMR",) and not rate.is_direct
        matrix = cross_rate_matrix(fixings)
        assert matrix[("EUR", "GBP")] == Decimal("1.25") / Decimal("1.50")
        assert len(matrix) == 6

    def test_consistency_check(self) -> None:
        good = [fx("EUR", "USD", "1.25"), fx("GBP", "USD", "1.50"), fx("GBP", "EUR", "1.2", source="BFIX")]
        assert check_triangular_consistency(good) == ()
        bad = good[:2] + [fx("GBP", "EUR", "1.25", source="BFIX")]
        found = check_triangular_consistency(bad)
        assert found and any(x.base == "GBP" and x.quote == "EUR" and x.via == "USD" for x in found)
        assert check_triangular_consistency(bad, tolerance="0.1") == ()


class TestFixingPool:
    def test_strict_selection(self) -> None:
        pool = FXFixingPool((fx("EUR", "USD", "1.10"), fx("EUR", "USD", "1.11", source="BFIX")))
        with pytest.raises(InvalidFXConversionError, match="must name a source"):
            pool.select(req("EUR", "USD"))
        assert pool.select(req("EUR", "USD", required_source="BFIX")).rate == Decimal("1.11")
        assert pool.select(req("USD", "EUR", required_source="WMR")).base == "EUR"
        assert pool.select(req("USD", "EUR", required_source="WMR", allow_inverse=False)) is None
        later = FXFixingRequirement(source_currency="EUR", target_currency="USD", conversion_date=date(2026, 7, 16))
        assert pool.select(later) is None
        assert pool.dates_for("USD", "EUR") == (DAY,)

    def test_duplicates_and_rate_sets(self) -> None:
        with pytest.raises(InvalidFXConversionError, match="Conflicting"):
            FXFixingPool((fx("EUR", "USD", "1.10"), fx("EUR", "USD", "1.20")))
        assert len(FXFixingPool((fx("EUR", "USD", "1.10"), fx("EUR", "USD", "1.10")))) == 1

        pool = FXFixingPool((fx("EUR", "USD", "1.10"), fx("USD", "JPY", "150")))
        assert pool.rate_set_for(req("EUR", "JPY")) is None  # triangulation not allowed
        rs = pool.rate_set_for(req("EUR", "JPY", allow_triangulation=True))
        assert rs is not None and len(rs) == 2

        pending = pending_fixings([req("EUR", "JPY"), req("EUR", "JPY"), req("USD", "USD"), req("GBP", "USD")], pool)
        assert [p.label for p in pending] == ["fx_fixing:EUR->JPY@2026-07-15", "fx_fixing:GBP->USD@2026-07-15"]


class TestBatchConversion:
    def test_dates_and_requirements(self) -> None:
        policy = ConversionPolicy(target_currency="USD", offset_days=-2)
        assert conversion_date_for(cf("A", "1", "EUR"), policy) == date(2026, 7, 13)
        fixed = ConversionPolicy(target_currency="USD", date_rule=ConversionDateRule.FIXED, fixed_date=DAY)
        assert conversion_date_for(cf("A", "1", "EUR", pay=None), fixed) == DAY
        with pytest.raises(ValueError):
            ConversionPolicy(target_currency="USD", date_rule=ConversionDateRule.FIXED)
        reqs = requirements_for([cf("A", "1", "EUR"), cf("B", "1", "USD"), cf("C", "1", "EUR", pay=None)],
                                ConversionPolicy(target_currency="USD"))
        assert len(reqs) == 1

    def test_convert_with_pool_fixed_rate_and_pending(self) -> None:
        pool = FXFixingPool((fx("EUR", "USD", "1.10"),))
        flows = [
            cf("EUR-1", "100", "EUR"),
            cf("USD-1", "5", "USD"),
            cf("GBP-1", "10", "GBP"),
            cf("CHF-1", "10", "CHF"),
            cf("NODATE", "1", "EUR", pay=None),
        ]
        policy = ConversionPolicy(
            target_currency="USD",
            fixed_rates=(ContractualFixedFXRate(base_currency="CHF", quote_currency="USD", rate=Decimal("1.2")),),
        )
        batch = convert_cashflows(flows, policy, pool=pool, id_suffix="-USD")
        assert [c.cashflow_id for c in batch.cashflows] == ["EUR-1-USD", "USD-1", "GBP-1-USD", "CHF-1-USD", "NODATE"]
        by_id = {c.cashflow_id: c for c in batch.cashflows}
        assert by_id["EUR-1-USD"].amount.value == Decimal("110.00")
        assert by_id["CHF-1-USD"].amount.value == Decimal("12.0")
        assert by_id["GBP-1-USD"].status is CashFlowStatus.UNRESOLVED
        assert by_id["GBP-1-USD"].amount.outstanding_inputs == ("fx_fixing:GBP->USD@2026-07-15",)
        assert [c.cashflow_id for c in batch.pending] == ["GBP-1-USD"]
        assert [c.cashflow_id for c in batch.undated] == ["NODATE"]
        assert not batch.is_complete
        bases = {o.conversion.rate_basis for o in batch.outcomes if o.conversion.resolved}
        assert bases == {FXRateBasis.DIRECT, FXRateBasis.CONTRACTUALLY_FIXED}


class TestMultiCurrency:
    def test_inspection_and_exposure(self) -> None:
        flows = [cf("A", "100", "EUR"), cf("B", "30", "EUR", receive=False), cf("C", "5", "USD"), cf("D", None, "USD")]
        assert currencies_of(flows) == ("EUR", "USD")
        assert [c.cashflow_id for c in split_by_currency(flows)["USD"]] == ["C", "D"]
        with pytest.raises(CurrencyMismatchError):
            require_single_currency(flows)
        assert require_single_currency(flows[:2]) == "EUR"
        basket = currency_exposure(flows)
        assert basket.get("EUR").amount == Decimal("70") and basket.get("USD").amount == Decimal("5")

    def test_reporting_valuation(self) -> None:
        flows = [cf("A", "100", "EUR"), cf("B", "10", "USD", receive=False), cf("C", "50", "GBP"), cf("D", None, "USD")]
        policy = ConversionPolicy(
            target_currency="USD", date_rule=ConversionDateRule.FIXED, fixed_date=DAY,
            target_role=CurrencyRole.REPORTING,
        )
        val = value_in_reporting_currency(flows, policy, pool=FXFixingPool((fx("EUR", "USD", "1.10"),)))
        assert val.lines["EUR"].reporting_value == Decimal("110.00")
        assert val.lines["USD"].reporting_value == Decimal("-10")
        assert val.missing_currencies == ("GBP",)
        assert val.unresolved_count == 1 and not val.is_complete
        assert val.total.amount == Decimal("100.00") and val.total.currency == "USD"
        with pytest.raises(ValueError):
            value_in_reporting_currency(flows, ConversionPolicy(target_currency="USD"))


class TestSettlementCurrency:
    def test_precedence(self) -> None:
        eur = cf("A", "100", "EUR")
        assert resolve_settlement_currency(eur).source is SettlementCurrencySource.CASHFLOW
        profile = MultiCurrencyProfile(settlement_currency="USD", eligible_payment_currencies=("EUR",))
        decision = resolve_settlement_currency(eur, profile)
        assert decision.settlement_currency == "USD" and decision.requires_conversion
        assert resolve_settlement_currency(eur, profile, override="EUR").source is SettlementCurrencySource.OVERRIDE
        with pytest.raises(CashFlowValidationError):
            resolve_settlement_currency(eur, profile, override="GBP")
        strict = MultiCurrencyProfile(eligible_payment_currencies=("USD",))
        with pytest.raises(CashFlowValidationError):
            resolve_settlement_currency(eur, strict)

    def test_convert_to_settlement_currency(self) -> None:
        profile = MultiCurrencyProfile(settlement_currency="USD", eligible_payment_currencies=("EUR",))
        pool = FXFixingPool((fx("EUR", "USD", "1.10"),))
        flows = [cf("A", "100", "EUR"), cf("B", "20", "EUR"), cf("C", "7", "USD")]
        result = convert_to_settlement_currency(flows, profile, pool=pool, overrides={"B": "EUR"})
        assert [str(c.currency) for c in result.cashflows] == ["USD", "EUR", "USD"]
        assert result.cashflows[0].amount.value == Decimal("110.00")
        assert set(result.batches) == {"EUR", "USD"} and result.is_complete
        with pytest.raises(CashFlowValidationError, match="unknown"):
            convert_to_settlement_currency(flows, profile, overrides={"ZZZ": "EUR"})
