"""Comprehensive unit tests for commodex.core.calendar.contract_cycles and cycles subpackage."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from commodex.core.calendar.contract_cycles import (
    ConditionalListingRule,
    ConsecutiveMonthRule,
    ContractCycle,
    ContractCycleRegistry,
    ContractListing,
    ContractSelectionPolicy,
    CycleType,
    DeferredListingRule,
    DelistingRule,
    EligibleMonthRule,
    ExclusionRule,
    ExplicitListingRule,
    HybridListingRule,
    ListingEvent,
    ListingEventType,
    ListingHorizonType,
    ListingLedger,
    ListingStatus,
    LMEPromptConfig,
    MaximumMaturityRule,
    PromptOverrideNotice,
    QuarterlyCycleRule,
    RollingHorizonRule,
    SuspensionRule,
    build_contract_chain,
    compare_contract_chains,
    compare_cycle_versions,
    explain_contract_listing,
    explain_lme_prompt,
    generate_contract_months,
    generate_custom_cycle,
    generate_deferred_contracts,
    generate_lme_prompts,
    generate_quarterly_cycle,
    generate_seasonal_cycle,
    generate_serial_contracts,
    get_active_contracts,
    get_active_contracts_as_of,
    get_contract_chain,
    get_contract_chain_as_of,
    get_contract_cycle,
    get_contract_cycle_as_of,
    get_contract_distance,
    get_contract_position,
    get_cycle_coverage,
    get_front_contract,
    get_listed_contracts_as_of,
    get_listing_events_as_of,
    get_nearest_contract,
    get_next_eligible_contract,
    get_next_listed_contract,
    get_nth_contract,
    get_previous_eligible_contract,
    get_previous_listed_contract,
    get_projected_contracts,
    is_valid_lme_prompt,
    reconstruct_contract_chain,
    register_contract_cycle,
    resolve_cash_prompt,
    resolve_rolling_prompt,
    resolve_three_month_prompt,
    resolve_tom_prompt,
    validate_contract_listing,
)
from commodex.core.calendar.enums import VerificationStatus
from commodex.core.calendar.exceptions import (
    ConflictingListingRuleError,
    ConflictingPromptOverrideError,
    ContractNotListedError,
    InvalidPromptHorizonError,
    ListingHorizonExceededError,
    UnsupportedContractMonthError,
)
from commodex.core.calendar.exchanges.validation import validate_reference_data
from commodex.core.calendar.prompts.enums import LMEPromptType
from commodex.core.calendar.tenors import (
    PromptDateTenor,
    Season,
    YearMonth,
    YearQuarter,
)
from commodex.core.calendar.types import CalendarProvenance, UTCTimestamp


def _prov(pub_dt: datetime) -> CalendarProvenance:
    return CalendarProvenance(
        source="exchange_notice",
        source_url="https://example.invalid/notice",
        published_at=UTCTimestamp(pub_dt),
        verification_status=VerificationStatus.SYNTHETIC,
    )


def test_data_defined_maximum_maturity_rule_reaches_public_cycle_loader():
    from commodex.core.calendar.cycles.base import cycle_from_dict

    cycle = cycle_from_dict(
        {
            "cycle_id": "EXAMPLE.BOUNDED",
            "product_id": "EXAMPLE.PRODUCT",
            "exchange_id": "EXAMPLE.VENUE",
            "cycle_type": "monthly",
            "listing_rules": [
                {
                    "type": "maximum_maturity",
                    "max_months": 12,
                    "terminal_date": "2028-12-31",
                }
            ],
        }
    )
    assert isinstance(cycle.listing_rules[0], MaximumMaturityRule)
    assert cycle.listing_rules[0].max_months == 12
    assert cycle.listing_rules[0].terminal_date == date(2028, 12, 31)


class TestPackagedCyclesAndEligibilityDistinction:
    def test_valid_vs_eligible_vs_listed_corn_and_soya(self):
        # F27 (Jan 2027) is a VALID YearMonth code, NOT eligible under CBOT Corn (H,K,N,U,Z)
        f27 = YearMonth(2027, 1)
        h27 = YearMonth(2027, 3)
        corn = get_contract_cycle("CBOT.CORN.ZC")
        assert corn.eligible_months == frozenset({3, 5, 7, 9, 12})
        with pytest.raises(UnsupportedContractMonthError):
            validate_contract_listing(corn, f27, reference_date=date(2026, 6, 1))

        # Eligible far-forward Z40 is eligible syntactically, not in 12-contract listed horizon
        z40 = YearMonth(2040, 12)
        assert (
            validate_contract_listing(
                corn, z40, reference_date=date(2026, 6, 1), require_listed=False
            )
            == ListingStatus.ELIGIBLE
        )
        with pytest.raises(ContractNotListedError):
            validate_contract_listing(
                corn, z40, reference_date=date(2026, 6, 1), require_listed=True
            )

        status_h27 = validate_contract_listing(
            corn, h27, reference_date=date(2026, 6, 1), require_listed=True
        )
        assert status_h27 == ListingStatus.ACTIVE
        expl = explain_contract_listing(corn, h27, reference_date=date(2026, 6, 1))
        assert expl["eligible"] is True
        assert expl["listed"] is True

        # Soybeans include F,H,K,N,Q,U,X
        soya = get_contract_cycle(exchange="CBOT", product="ZS")
        assert (
            validate_contract_listing(soya, f27, reference_date=date(2026, 6, 1))
            == ListingStatus.ACTIVE
        )
        cov = get_cycle_coverage("CBOT.CORN.ZC")
        assert cov["cycle_id"] == "CBOT.CORN.ZC"

    def test_eligibility_navigation_and_exclusions(self):
        corn = get_contract_cycle("CBOT.CORN.ZC")
        months = generate_contract_months(corn, start=YearMonth(2027, 1), count=5)
        assert months == (
            YearMonth(2027, 3),
            YearMonth(2027, 5),
            YearMonth(2027, 7),
            YearMonth(2027, 9),
            YearMonth(2027, 12),
        )
        assert get_next_eligible_contract(corn, YearMonth(2027, 12)) == YearMonth(
            2028, 3
        )
        assert get_previous_eligible_contract(corn, YearMonth(2027, 3)) == YearMonth(
            2026, 12
        )

        # Exclusion rule removes a specific month even if in eligible set
        prov = _prov(datetime(2026, 1, 1, tzinfo=UTC))
        custom = ContractCycle(
            cycle_id="CUSTOM.TEST",
            product_id="TEST",
            exchange_id="EXCHANGE.TEST",
            venue_id=None,
            tenor_type="monthly",
            cycle_type=CycleType.CUSTOM_MONTHLY,
            eligible_months=frozenset({1, 2, 3, 4}),
            listing_rules=(
                RollingHorizonRule(
                    horizon_type=ListingHorizonType.ELIGIBLE_CONTRACTS, count=4
                ),
            ),
            exclusion_rules=(
                ExclusionRule(
                    excluded_tenors=frozenset({YearMonth(2027, 2)}), reason="holiday"
                ),
            ),
            calendar_id="BUSINESS.UTC",
            effective_from=date(2026, 1, 1),
            effective_to=None,
            version="1.0",
            provenance=prov,
        )
        gen = generate_contract_months(custom, start=YearMonth(2027, 1), count=3)
        assert gen == (YearMonth(2027, 1), YearMonth(2027, 3), YearMonth(2027, 4))


class TestHybridRulesAndContractChains:
    def test_hybrid_serial_quarterly_deferred_and_suspensions(self):
        prov = _prov(datetime(2026, 1, 1, tzinfo=UTC))
        rule = HybridListingRule(
            (
                ConsecutiveMonthRule(count=2),
                QuarterlyCycleRule(months=frozenset({3, 6, 9, 12}), count=2),
                DeferredListingRule(months=frozenset({12}), count=1),
                ConditionalListingRule(
                    condition_id="EXTRA_SERIES",
                    active=False,
                    rule=ExplicitListingRule((YearMonth(2029, 1),)),
                ),
            )
        )
        cycle = ContractCycle(
            cycle_id="ENERGY.HYBRID",
            product_id="HYB",
            exchange_id="EXCHANGE.ICE",
            venue_id=None,
            tenor_type="monthly",
            cycle_type=CycleType.HYBRID,
            eligible_months=frozenset(range(1, 13)),
            listing_rules=(rule,),
            exclusion_rules=(
                SuspensionRule(suspended_tenors=frozenset({YearMonth(2027, 2)})),
                DelistingRule(delisted_tenors=frozenset({YearMonth(2027, 9)})),
            ),
            calendar_id="BUSINESS.UTC",
            effective_from=date(2026, 1, 1),
            effective_to=None,
            version="1.0",
            provenance=prov,
        )
        chain_all = get_contract_chain(
            cycle,
            reference_date=date(2027, 1, 5),
            policy=ContractSelectionPolicy.EARLIEST_ELIGIBLE,
        )
        assert YearMonth(2027, 1) in chain_all
        assert YearMonth(2027, 3) in chain_all

        active = get_active_contracts(cycle, reference_date=date(2027, 1, 5))
        active_tenors = {c.tenor for c in active}
        assert YearMonth(2027, 2) not in active_tenors  # suspended
        assert YearMonth(2027, 9) not in active_tenors  # delisted

        front = get_front_contract(
            cycle,
            reference_date=date(2027, 1, 5),
            policy=ContractSelectionPolicy.EXCLUDE_DELIVERY_PERIOD,
        )
        assert front == YearMonth(2027, 3)  # Jan is in delivery, Feb is suspended
        assert get_nth_contract(active, 1).tenor == YearMonth(2027, 1)
        assert get_contract_position(chain_all, YearMonth(2027, 3)) >= 2
        assert (
            get_contract_distance(chain_all, YearMonth(2027, 1), YearMonth(2027, 3)) > 0
        )
        assert get_next_listed_contract(chain_all, YearMonth(2027, 1)) > YearMonth(
            2027, 1
        )
        assert get_previous_listed_contract(chain_all, YearMonth(2027, 3)) < YearMonth(
            2027, 3
        )
        assert get_nearest_contract(chain_all, date(2027, 3, 2)) == YearMonth(2027, 3)

        projected = get_projected_contracts(
            cycle, reference_date=date(2027, 1, 5), count=8
        )
        assert isinstance(projected, tuple)

        assert generate_serial_contracts(date(2027, 1, 5), 2) == (
            YearMonth(2027, 1),
            YearMonth(2027, 2),
        )
        assert YearMonth(2027, 12) in generate_deferred_contracts(
            cycle, date(2027, 1, 5), after_months=6, years_forward=1
        )
        assert generate_quarterly_cycle(2027, 2) == (
            YearQuarter(2027, 1),
            YearQuarter(2027, 2),
        )
        assert generate_seasonal_cycle(2027, 2) == (
            Season(2027, "SUMMER"),
            Season(2027, "WINTER"),
        )
        assert generate_custom_cycle(frozenset({1, 5}), date(2027, 1, 1), count=2) == (
            YearMonth(2027, 1),
            YearMonth(2027, 5),
        )

        with pytest.raises(ConflictingListingRuleError):
            ContractCycle(
                cycle_id="CONFLICT.TEST",
                product_id="BAD",
                exchange_id="EXCHANGE.TEST",
                venue_id=None,
                tenor_type="monthly",
                cycle_type=CycleType.CUSTOM_MONTHLY,
                eligible_months=frozenset({12}),
                listing_rules=(EligibleMonthRule(months=frozenset({12})),),
                exclusion_rules=(ExclusionRule(excluded_months=frozenset({12})),),
                calendar_id="BUSINESS.UTC",
                effective_from=date(2026, 1, 1),
                effective_to=None,
                version="1.0",
                provenance=prov,
            )
        with pytest.raises(ListingHorizonExceededError):
            get_nth_contract(active, 99)


class TestLMEIrregularPromptCurve:
    def test_cash_tom_3m_and_product_specific_horizons(self):
        ref = date(2027, 3, 16)  # Tuesday
        copper = get_contract_cycle("LME.COPPER.CA")
        tin = get_contract_cycle("LME.TIN.SN")

        assert copper.maximum_prompt_months == 123
        assert tin.maximum_prompt_months == 15

        cash = resolve_cash_prompt(ref, cycle=copper)
        tom = resolve_tom_prompt(ref, cycle=copper)
        p3m = resolve_three_month_prompt(ref, cycle=copper)
        assert isinstance(cash, PromptDateTenor)
        assert tom.prompt_date == date(2027, 3, 17)
        assert cash.prompt_date == date(2027, 3, 18)
        assert p3m.prompt_date == date(2027, 6, 16)
        assert cash.is_rolling is True
        assert p3m.is_rolling is True

        # Product max horizon enforced: 27M valid on Copper (123M) and Zinc (63M), rejected on Tin (15M)
        p27_cu = resolve_rolling_prompt(ref, months=27, cycle=copper)
        assert p27_cu.prompt_type == LMEPromptType.ROLLING_MONTHS
        with pytest.raises(InvalidPromptHorizonError):
            resolve_rolling_prompt(ref, months=27, cycle=tin)

        # Curve contains tom, daily (Cash onward), weekly Wednesdays, and monthly 3rd Wednesdays
        curve_tin = generate_lme_prompts(ref, cycle=tin)
        buckets = {p.prompt_type for p in curve_tin}
        assert resolve_cash_prompt(ref, cycle=tin).prompt_type == LMEPromptType.CASH
        assert LMEPromptType.TOM in buckets
        assert LMEPromptType.DAILY in buckets
        assert LMEPromptType.WEEKLY in buckets
        assert LMEPromptType.MONTHLY in buckets

        # Override exclude & retain notices and conflict check
        cfg = LMEPromptConfig(
            product_id="CA",
            max_horizon_months=12,
            overrides=(
                PromptOverrideNotice(prompt_date=date(2027, 6, 16), action="exclude"),
            ),
        )
        p3m_shifted = resolve_three_month_prompt(ref, config=cfg)
        assert p3m_shifted.prompt_date != date(2027, 6, 16)
        assert not is_valid_lme_prompt(date(2027, 6, 16), ref, config=cfg)
        expl = explain_lme_prompt(date(2027, 6, 16), ref, config=cfg)
        assert expl["valid"] is False

        with pytest.raises(ConflictingPromptOverrideError):
            LMEPromptConfig(
                product_id="CA",
                overrides=(
                    PromptOverrideNotice(date(2027, 6, 16), action="exclude"),
                    PromptOverrideNotice(date(2027, 6, 16), action="retain"),
                ),
            )


class TestPointInTimeBitemporalListingHistory:
    def test_point_in_time_amendments_prevent_lookahead(self):
        t_jan = UTCTimestamp(datetime(2026, 1, 1, tzinfo=UTC))
        t_dec5 = UTCTimestamp(datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
        t_dec10 = UTCTimestamp(datetime(2026, 12, 10, 12, 0, tzinfo=UTC))
        t_dec12 = UTCTimestamp(datetime(2026, 12, 12, 12, 0, tzinfo=UTC))

        base_cycle = get_contract_cycle("CBOT.CORN.ZC")
        ev_init = ListingEvent(
            event_id="EV-1",
            product_id="CBOT.ZC",
            event_type=ListingEventType.INITIAL_CONTRACT_LISTING,
            affected_tenors=(YearMonth(2027, 3), YearMonth(2027, 5)),
            published_at=t_jan,
            recorded_at=t_jan,
            effective_at=t_jan,
            supersedes=(),
            provenance=_prov(t_jan.value),
            cycle=base_cycle,
        )
        # On Dec 10, exchange adds February (G) serial contract — backtest as of Dec 5 must NOT see it
        ev_amend = ListingEvent(
            event_id="EV-2",
            product_id="CBOT.ZC",
            event_type=ListingEventType.CONTRACT_CYCLE_AMENDMENT,
            affected_tenors=(YearMonth(2027, 2),),
            published_at=t_dec10,
            recorded_at=t_dec10,
            effective_at=t_dec10,
            supersedes=(),
            provenance=_prov(t_dec10.value),
            new_eligible_months=frozenset({2, 3, 5, 7, 9, 12}),
        )
        ev_add = ListingEvent(
            event_id="EV-3",
            product_id="CBOT.ZC",
            event_type=ListingEventType.ADDITIONAL_MATURITY_LISTING,
            affected_tenors=(YearMonth(2027, 2),),
            published_at=t_dec10,
            recorded_at=t_dec10,
            effective_at=t_dec10,
            supersedes=(),
            provenance=_prov(t_dec10.value),
        )
        ledger = (
            ListingLedger("CBOT.ZC")
            .append_event(ev_init)
            .append_event(ev_amend)
            .append_event(ev_add)
        )

        assert len(get_listing_events_as_of(ledger, t_dec5)) == 1
        assert len(get_listing_events_as_of(ledger, t_dec12)) == 3

        cyc_dec5 = get_contract_cycle_as_of(ledger, t_dec5)
        cyc_dec12 = get_contract_cycle_as_of(ledger, t_dec12)
        assert 2 not in cyc_dec5.eligible_months
        assert 2 in cyc_dec12.eligible_months
        assert compare_cycle_versions(cyc_dec5, cyc_dec12)["added_months"] == [2]

        chain_dec5 = get_contract_chain_as_of(
            ledger, reference_date=date(2026, 12, 1), as_of=t_dec5
        )
        chain_dec12 = get_contract_chain_as_of(
            ledger, reference_date=date(2026, 12, 1), as_of=t_dec12
        )
        diff = compare_contract_chains(chain_dec5, chain_dec12)
        assert YearMonth(2027, 2) in diff["added"]
        assert YearMonth(2027, 2) not in chain_dec5

        listed_dec5 = get_listed_contracts_as_of(
            ledger, reference_date=date(2026, 12, 1), as_of=t_dec5
        )
        active_dec12 = get_active_contracts_as_of(
            ledger, reference_date=date(2026, 12, 1), as_of=t_dec12
        )
        assert all(isinstance(x, ContractListing) for x in listed_dec5)
        assert any(x.tenor == YearMonth(2027, 2) for x in active_dec12)
        assert (
            reconstruct_contract_chain(
                ledger, as_of=t_dec5, reference_date=date(2026, 12, 1)
            )
            == chain_dec5
        )


class TestPackagedReferenceDataAndCustomRegistration:
    def test_packaged_reference_data_checksums_and_coverage(self):
        report = validate_reference_data()
        assert report["integrity_valid"] is True
        assert report["files_checked"] >= 50
        # Verify multiple commodities across packaged catalog resolve cleanly
        for cid in (
            "CBOT.CORN.ZC",
            "CME.LIVE_CATTLE.LE",
            "ICE.BRENT.B",
            "ICE.EUA.CFI",
            "LME.COPPER.CA",
            "LME.ZINC.ZS",
        ):
            assert get_contract_cycle(cid).cycle_id == cid

        # Standalone registry register/build_contract_chain check
        reg = ContractCycleRegistry(load_defaults=False)
        sample = register_contract_cycle(
            get_contract_cycle("CBOT.CORN.ZC"), registry=reg
        )
        assert sample.cycle_id == "CBOT.CORN.ZC"
        chain = build_contract_chain(
            [YearMonth(2027, 5), YearMonth(2027, 3), YearMonth(2027, 3)]
        )
        assert chain == (YearMonth(2027, 3), YearMonth(2027, 5))
