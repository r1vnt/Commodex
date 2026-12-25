"""Futures margin records: supplied requirements, account balances by economic meaning, and calls."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from commodex.core.conventions.collateral.haircuts import CollateralHaircutRule
from commodex.core.conventions.collateral.minimum_transfer import (
    MinimumTransferAmountConvention,
)
from commodex.core.conventions.collateral.remuneration import (
    CashCollateralRemunerationRule,
)
from commodex.instruments import futures as fu
from commodex.instruments.base.references import MarketReference
from commodex.instruments.cashflows.margin.classification import CollateralAssetKind
from commodex.instruments.cashflows.margin.margin_calls import MarginCallStatus
from commodex.instruments.cashflows.references import PartyReference
from commodex.instruments.futures import contracts as fc
from commodex.instruments.futures import margin as fm
from commodex.instruments.futures import settlement as fs
from commodex.instruments.observables.types import CommodityReference
from commodex.instruments.specifications.types import SpecificationReference

T0 = datetime(2027, 1, 4, 9, tzinfo=UTC)
HOLDER, CCP = PartyReference(party_id="A1", role="holder"), PartyReference(party_id="CCP", role="clearing_house")


def requirement(initial="6000", maintenance="5500", version=1, effective=T0, received=T0, **extra):
    return fm.MarginRequirement(requirement_id=f"R{version}", account_id="A1", currency="USD", initial=D(initial),
                                maintenance=D(maintenance), effective_at=effective, received_at=received,
                                source="SYNTHETIC.CCP", version=version, model_reference="supplied", **extra)


def account(balance="5100", **terms):
    entry = fm.MarginEntry(entry_id="D1", kind="deposit", amount=D(balance), effective_at=T0, recorded_at=T0)
    return fm.MarginAccount(account_id="A1", currency="USD", entries=(entry,), **terms)


BOOK = fm.MarginRequirementBook.of([requirement()])


class TestCalls:
    def test_spec_example_restores_to_initial_and_the_level_is_configurable(self) -> None:
        at = T0 + timedelta(hours=1)
        default = fm.evaluate_call(account(), BOOK, at)
        assert default.triggered and default.call_amount == D(900) and default.restoration_level == D(6000)
        levels = {
            "maintenance": fm.CallPolicy(restoration="maintenance"),
            "stated": fm.CallPolicy(restoration="stated", stated_level=D(5800)),
            "multiple": fm.CallPolicy(restoration="multiple_of_initial", multiple=D("1.1")),
        }
        assert {k: fm.evaluate_call(account(), BOOK, at, policy=p).call_amount for k, p in levels.items()} == \
            {"maintenance": D(400), "stated": D(700), "multiple": D(1500)}
        with pytest.raises(fu.FuturesValidationError, match="below the maintenance"):
            fm.evaluate_call(account(), BOOK, at, policy=fm.CallPolicy(restoration="stated", stated_level=D(5000)))

    def test_no_call_above_maintenance_excess_and_minimum_transfer(self) -> None:
        at = T0 + timedelta(hours=1)
        quiet = fm.evaluate_call(account("5600"), BOOK, at)
        assert not quiet.triggered and quiet.call_amount == 0 and quiet.excess == 0
        assert fm.evaluate_call(account("6500"), BOOK, at).excess == D(500)
        strict = fm.evaluate_call(account("5600"), BOOK, at, policy=fm.CallPolicy(trigger="below_initial"))
        assert strict.call_amount == D(400)
        rounded = fm.CallPolicy(minimum_transfer=MinimumTransferAmountConvention(
            amount=D(250), currency="USD", rounding_increment=D(500)))
        assert fm.evaluate_call(account(), BOOK, at, policy=rounded).call_amount == D(1000)
        small = fm.CallPolicy(minimum_transfer=MinimumTransferAmountConvention(amount=D(1000), currency="USD"))
        assert fm.evaluate_call(account(), BOOK, at, policy=small).call_amount == 0

    def test_calls_are_issued_and_tracked_on_the_shared_record(self) -> None:
        evaluation = fm.evaluate_call(account(), BOOK, T0 + timedelta(hours=1))
        call = fm.issue_call(evaluation, call_id="MC1", instrument_id="BZ-2027-03", caller=CCP, responder=HOLDER)
        assert call.called_amount == D(900) and call.deadline_at == call.issued_at + timedelta(hours=1)
        assert fm.call_position(call, T0 + timedelta(hours=3))[2]  # overdue
        paid = call.record_fulfilment(fulfilment_id="P1", asset_kind=CollateralAssetKind.CASH,
                                      delivery_currency="USD", delivered_amount=D(900),
                                      fulfilled_at=T0 + timedelta(minutes=90))
        assert fm.call_position(paid, T0 + timedelta(hours=3)) == (MarginCallStatus.FULFILLED, D(0), False)


class TestRequirements:
    def test_versions_effective_and_received_times(self) -> None:
        later = T0 + timedelta(days=1)
        book = BOOK.add(requirement("7000", "6500", version=2, effective=later, received=later + timedelta(hours=2)))
        assert book.in_force("A1", later + timedelta(hours=1)).initial == D(6000)  # not yet received
        assert book.in_force("A1", later + timedelta(hours=3)).initial == D(7000)
        with pytest.raises(fu.FuturesValidationError, match="maintenance <= initial"):
            requirement("5000", "5500")

    def test_narrower_requirements_add_up_but_never_mix_with_a_total(self) -> None:
        contracts = fm.MarginRequirementBook.of([
            requirement("4000", "3600", scope="contract", scope_id="BZ-2027-03"),
            requirement("2000", "1900", scope="contract", scope_id="BZ-2027-04")])
        total = contracts.in_force("A1", T0)
        assert (total.initial, total.maintenance, len(total.components)) == (D(6000), D(5500), 2)
        with pytest.raises(fu.FuturesValidationError, match="account total and narrower"):
            contracts.add(requirement()).in_force("A1", T0)


class TestAccount:
    def brent(self):
        return fc.cash_settled_product(
            product_id="BZ", specification=SpecificationReference(specification_id="SYNTHETIC.BZ"),
            commodity=CommodityReference(commodity_id="BRENT"),
            market_reference=MarketReference(market_id="SYNTHETIC.ICE", market_type="exchange"),
            economics=fu.ContractEconomics(contract_size=1000, size_unit="bbl", currency="USD",
                                           quotation_unit="USD/bbl", tick_size=D("0.01")))

    def variation(self, instrument):
        return fs.strike_variation(cashflow_id="VM1", instrument=instrument, holder=HOLDER, clearing_house=CCP,
                                   session=date(2027, 1, 4), payment_date=date(2027, 1, 5), opening=2,
                                   prior_price=D(80), settlement_price=D("79.40"))

    def test_balance_by_meaning_with_haircut_collateral(self) -> None:
        from commodex.core.calendar.lifecycle.enums import (
            ContractEventType,
            EventApplicability,
            EventResolutionStatus,
            LifecycleCompleteness,
            SettlementMethod,
        )
        from commodex.core.calendar.lifecycle.types import (
            ContractEvent,
            ContractLifecycle,
            ContractReference,
        )
        from commodex.core.calendar.types import YearMonth

        maturity = fu.FuturesMaturity.monthly(2027, 3)
        lifecycle = ContractLifecycle(
            contract=ContractReference(contract_id="BZ-2027-03", product_id="BZ", tenor=YearMonth(2027, 3)),
            definition_version="1", windows=(), settlement_method=SettlementMethod.CASH, as_of=None,
            recorded_as_of=None, registry_hash="synthetic", completeness=LifecycleCompleteness.COMPLETE,
            events=(ContractEvent(contract_id="BZ-2027-03", event_type=ContractEventType.LTD, occurrence_index=0,
                                  value=date(2027, 1, 29), applicability=EventApplicability.REQUIRED,
                                  status=EventResolutionStatus.CONFIRMED, rule_id="r", rule_version="1"),))
        instrument = self.brent().create_instrument(maturity=maturity, lifecycle=lifecycle)
        bond = CollateralHaircutRule(asset_class="sovereign_bond", base_haircut_rate=D("0.02"))
        later = T0 + timedelta(days=1)
        acct = account("6000").record_variation(self.variation(instrument), entry_id="V1", holder=HOLDER,
                                                effective_at=later)
        acct = acct.record(fm.MarginEntry(entry_id="N1", kind="non_cash_posted", asset_id="UST-2030",
                                          haircut=bond, effective_at=later, recorded_at=later))
        with pytest.raises(fu.FuturesValidationError, match="no valuation"):
            fm.evaluate_call(acct, BOOK, later)
        acct = acct.value(fm.CollateralValuation(asset_id="UST-2030", market_value=D(1000), valued_at=later))
        balance = acct.balance(later)
        assert (balance.cash, balance.collateral_value, balance.total) == (D(4800), D(980), D(5780))
        assert (balance.realised_settlement, balance.deposits) == (D(-1200), D(6000))
        assert acct.entries[1].meaning is fm.EconomicMeaning.REALISED_SETTLEMENT
        ctm = account("6000", variation_treatment="collateralised_to_market")
        with pytest.raises(fu.FuturesValidationError, match="realised_derivative_settlement"):
            ctm.record_variation(self.variation(instrument), entry_id="V1", holder=HOLDER, effective_at=later)

    def test_collateral_to_market_interest_follows_the_balance(self) -> None:
        def ctm_entry(eid, amount, day):
            moment = datetime(2027, 1, day, tzinfo=UTC)
            return fm.MarginEntry(entry_id=eid, kind="variation_collateral", amount=D(amount), effective_at=moment,
                                  recorded_at=moment)
        acct = fm.MarginAccount(account_id="A1", currency="USD", variation_treatment="collateralised_to_market",
                                entries=(ctm_entry("C1", "36000", 1), ctm_entry("C2", "-18000", 11)))
        rule = CashCollateralRemunerationRule(currency="USD", reference_rate_id="SYNTHETIC.RATE",
                                              day_count_convention="ACT/360")
        entry = acct.collateral_interest(rule, benchmark_rate=D("0.05"), start=date(2027, 1, 1),
                                         end=date(2027, 1, 21), entry_id="I1", recorded_at=datetime(2027, 1, 21,
                                                                                                    tzinfo=UTC))
        # Received 36,000 for 10 days then 18,000 for 10 days at 5% ACT/360: the holder pays 75.
        assert entry.amount == D(-75) and entry.meaning is fm.EconomicMeaning.INTEREST
