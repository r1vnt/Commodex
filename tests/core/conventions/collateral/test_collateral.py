from datetime import date, time
from decimal import Decimal

import pytest

from commodex.core.conventions import collateral
from commodex.core.conventions.collateral import (
    CashCollateralRemunerationRule,
    CollateralArrangementType,
    CollateralAssetClass,
    CollateralContext,
    CollateralConvention,
    CollateralEligibilityConvention,
    CollateralHaircutRule,
    CollateralPartyRole,
    CollateralRemunerationConvention,
    CollateralSubstitutionConvention,
    CollateralTransferStructure,
    CollateralValidationError,
    ConcentrationLimitBasis,
    ConcentrationLimitRule,
    EligibleCollateralAsset,
    ExposureThresholdConvention,
    HaircutMethod,
    HaircutScheduleConvention,
    HaircutTier,
    MarginCurrencyConvention,
    MarginFrequencyConvention,
    MarginFrequencyType,
    MarginRoundingDirection,
    MarginType,
    MinimumTransferAmountConvention,
    NegativeRatePolicy,
    RehypothecationConvention,
    RehypothecationPermission,
    RemunerationCompounding,
    SegregationConvention,
    SegregationModel,
    SubstitutionSettlementOrder,
    ThresholdTier,
    ensure_valid_collateral_convention,
    validate_collateral_convention,
)
from commodex.core.conventions.day_count.registry import DEFAULT_REGISTRY
from commodex.core.conventions.enums import ConventionFamily


def test_bilateral_csa_eligibility_haircuts_thresholds_mta_and_remuneration():
    eligibility = CollateralEligibilityConvention(
        eligible_assets=(
            EligibleCollateralAsset(
                asset_class=CollateralAssetClass.CASH,
                currencies=("USD", "EUR"),
            ),
            EligibleCollateralAsset(
                asset_class=CollateralAssetClass.SOVEREIGN_BOND,
                currencies=("USD",),
                issuers=("US_TREASURY",),
                minimum_credit_rating="AA-",
                max_remaining_maturity_days=3650,
                eligible_for_margin_types=(MarginType.INITIAL_MARGIN,),
            ),
        ),
        concentration_limits=(
            ConcentrationLimitRule(
                basis=ConcentrationLimitBasis.ISSUER,
                max_portfolio_share=Decimal("0.25"),
            ),
            ConcentrationLimitRule(
                basis=ConcentrationLimitBasis.ASSET_CLASS,
                scope_identifier="sovereign_bond",
                max_absolute_amount=Decimal("50000000"),
                currency="USD",
            ),
        ),
        segregation=SegregationConvention(
            model=SegregationModel.THIRD_PARTY_CUSTODIAN,
            transfer_structure=CollateralTransferStructure.SECURITY_INTEREST,
            applies_to_margin_types=(MarginType.INITIAL_MARGIN,),
            custodian_reference="BNY_MELLON_TRIPARTY",
        ),
        rehypothecation=RehypothecationConvention(
            permission=RehypothecationPermission.PERMITTED_WITH_CAP,
            applies_to_margin_types=(MarginType.VARIATION_MARGIN,),
            max_rehypothecation_fraction=Decimal("0.50"),
            agreement_reference="ISDA-CSA-2016",
        ),
    )
    assert eligibility.is_asset_class_eligible(CollateralAssetClass.CASH, currency="USD") is True
    assert eligibility.is_asset_class_eligible(CollateralAssetClass.CASH, currency="GBP") is False
    assert eligibility.concentration_limits[0].is_share_within_limit(Decimal("0.20")) is True
    assert eligibility.concentration_limits[0].is_share_within_limit(Decimal("0.30")) is False
    assert eligibility.rehypothecation is not None and eligibility.rehypothecation.is_permitted is True

    # Haircuts (maturity schedule + FX mismatch)
    ust_rule = CollateralHaircutRule(
        asset_class=CollateralAssetClass.SOVEREIGN_BOND,
        method=HaircutMethod.MATURITY_SCHEDULE,
        base_haircut_rate=Decimal("0.02"),
        fx_mismatch_haircut_rate=Decimal("0.08"),
        tiers=(
            HaircutTier(min_maturity_days=0, max_maturity_days=365, haircut_rate=Decimal("0.005")),
            HaircutTier(min_maturity_days=366, max_maturity_days=1825, haircut_rate=Decimal("0.02")),
            HaircutTier(min_maturity_days=1826, max_maturity_days=3650, haircut_rate=Decimal("0.04")),
        ),
    )
    assert ust_rule.effective_haircut(remaining_maturity_days=1000) == Decimal("0.02")
    assert ust_rule.effective_haircut(remaining_maturity_days=1000, currency_mismatch=True) == Decimal("0.10")
    assert ust_rule.collateral_value(Decimal("1000000"), remaining_maturity_days=1000) == Decimal("980000.00")

    haircuts = HaircutScheduleConvention(
        rules=(
            CollateralHaircutRule(asset_class=CollateralAssetClass.CASH, base_haircut_rate=Decimal("0")),
            ust_rule,
        ),
    )

    # Exposure thresholds (with rating tiers)
    thresh = ExposureThresholdConvention(
        currency="USD",
        threshold_amount=Decimal("5000000"),
        applies_to_party=CollateralPartyRole.MUTUAL,
        rating_tiers=(
            ThresholdTier(credit_rating="AAA", is_unlimited=True),
            ThresholdTier(credit_rating="BBB", threshold_amount=Decimal("1000000")),
        ),
    )
    assert thresh.excess_exposure(Decimal("7000000")) == Decimal("2000000")
    assert thresh.excess_exposure(Decimal("7000000"), credit_rating="AAA") == Decimal("0")
    assert thresh.excess_exposure(Decimal("7000000"), credit_rating="BBB") == Decimal("6000000")

    # MTA and rounding
    mta = MinimumTransferAmountConvention(
        amount=Decimal("250000"),
        currency="USD",
        rounding_increment=Decimal("10000"),
        rounding_direction=MarginRoundingDirection.UP,
        waive_mta_on_full_return=True,
    )
    assert mta.requires_transfer(Decimal("200000")) is False
    assert mta.requires_transfer(Decimal("200000"), is_full_return=True) is True
    assert mta.rounded_transfer_amount(Decimal("253400")) == Decimal("260000")
    assert mta.rounded_transfer_amount(Decimal("100000")) == Decimal("0")

    # Remuneration with real DayCountConvention integration (ACT/360)
    usd_rem = CashCollateralRemunerationRule(
        currency="USD",
        reference_rate_id="SOFR",
        spread_bps=Decimal("-10"),
        day_count_convention=DEFAULT_REGISTRY.get("ACT/360"),
        compounding=RemunerationCompounding.DAILY_COMPOUNDED,
        negative_rate_policy=NegativeRatePolicy.FLOOR_AT_ZERO,
        calendar_id="USNY",
    )
    assert usd_rem.day_count_id == "ACT/360"
    assert usd_rem.effective_rate(Decimal("0.0500")) == Decimal("0.0490")
    assert usd_rem.effective_rate(Decimal("-0.0050")) == Decimal("0")
    # 30 days on ACT/360 = 1/12; 1,200,000 * 0.0490 * (30/360) = 4,900
    accrued = usd_rem.simple_interest_accrual(
        Decimal("1200000"), Decimal("0.0500"), date(2026, 6, 1), date(2026, 7, 1)
    )
    assert abs(accrued - Decimal("4900")) < Decimal("1e-12")

    conv = CollateralConvention(
        convention_id="CSA-USD-COMMODITIES",
        version="1",
        arrangement_type=CollateralArrangementType.BILATERAL_CSA,
        eligibility=eligibility,
        margin_currency=MarginCurrencyConvention(
            base_currency="USD",
            eligible_currencies=("USD", "EUR"),
            fx_rate_source_reference="WMR_1600_LDN",
            cross_currency_haircut_applicable=True,
            default_cross_currency_haircut=Decimal("0.08"),
        ),
        haircuts=haircuts,
        thresholds=(thresh,),
        minimum_transfer=mta,
        margin_frequencies=(
            MarginFrequencyConvention(
                frequency=MarginFrequencyType.DAILY,
                margin_type=MarginType.VARIATION_MARGIN,
                valuation_time=time(17, 0),
                notification_cutoff_time=time(10, 0),
                timezone="America/New_York",
                calendar_id="USNY",
                delivery_lag_days=1,
                delivery_lag_is_business_days=True,
            ),
            MarginFrequencyConvention(
                frequency=MarginFrequencyType.INTRADAY,
                margin_type=MarginType.VARIATION_MARGIN,
                intraday_trigger_reference="INTRADAY_MOVE_GT_5PCT",
            ),
        ),
        remuneration=CollateralRemunerationConvention(rules=(usd_rem,)),
        substitution=CollateralSubstitutionConvention(
            substitution_permitted=True,
            requires_receiver_consent=False,
            settlement_order=SubstitutionSettlementOrder.NEW_COLLATERAL_FIRST,
            permitted_replacement_classes=(
                CollateralAssetClass.CASH,
                CollateralAssetClass.SOVEREIGN_BOND,
            ),
        ),
        agreement_reference="ISDA-2016-VM-CSA",
    )
    assert conv.family is ConventionFamily.COLLATERAL
    assert ensure_valid_collateral_convention(conv) is conv

    ctx = CollateralContext(
        agreement_id="CSA-001", clearing_house_id="CME", currency="usd", as_of=date(2026, 6, 1)
    )
    assert ctx.to_convention_context().currency == "USD"


def test_exchange_cleared_collateral_with_lc_and_commodity_warrants():
    elig = CollateralEligibilityConvention(
        eligible_assets=(
            EligibleCollateralAsset(asset_class=CollateralAssetClass.CASH, currencies=("USD",)),
            EligibleCollateralAsset(
                asset_class=CollateralAssetClass.LETTER_OF_CREDIT,
                currencies=("USD",),
                eligible_for_margin_types=(MarginType.INITIAL_MARGIN,),
            ),
            EligibleCollateralAsset(
                asset_class=CollateralAssetClass.COMMODITY_WARRANT,
                eligible_for_margin_types=(MarginType.INITIAL_MARGIN,),
            ),
        ),
        segregation=SegregationConvention(
            model=SegregationModel.LSOC,
            transfer_structure=CollateralTransferStructure.PLEDGE,
            applies_to_margin_types=(MarginType.INITIAL_MARGIN,),
        ),
        rehypothecation=RehypothecationConvention(
            permission=RehypothecationPermission.PROHIBITED,
            applies_to_margin_types=(MarginType.INITIAL_MARGIN,),
        ),
    )
    conv = CollateralConvention(
        convention_id="CLEARING-LSOC-STD",
        version="1",
        arrangement_type=CollateralArrangementType.EXCHANGE_CLEARED,
        eligibility=elig,
        margin_currency=MarginCurrencyConvention(
            base_currency="USD", eligible_currencies=("USD",)
        ),
        margin_frequencies=(
            MarginFrequencyConvention(
                frequency=MarginFrequencyType.DAILY,
                margin_type=MarginType.VARIATION_MARGIN,
                delivery_lag_days=0,
            ),
        ),
    )
    assert validate_collateral_convention(conv) == ()


def test_validation_catches_inconsistencies_and_public_exports():
    bad = CollateralConvention(
        convention_id="BAD-CSA",
        version="1",
        arrangement_type=CollateralArrangementType.EXCHANGE_CLEARED,
        eligibility=CollateralEligibilityConvention(
            eligible_assets=(
                EligibleCollateralAsset(asset_class=CollateralAssetClass.CASH, currencies=("USD",)),
            ),
        ),
        margin_currency=MarginCurrencyConvention(
            base_currency="USD",
            eligible_currencies=("EUR",),
        ),
        haircuts=HaircutScheduleConvention(
            rules=(
                CollateralHaircutRule(
                    asset_class=CollateralAssetClass.GOLD_BULLION,
                    base_haircut_rate=Decimal("0.15"),
                ),
            ),
        ),
        minimum_transfer=MinimumTransferAmountConvention(amount=Decimal("100000"), currency="GBP"),
        remuneration=CollateralRemunerationConvention(
            rules=(CashCollateralRemunerationRule(currency="EUR", reference_rate_id="ESTR"),)
        ),
        substitution=CollateralSubstitutionConvention(
            permitted_replacement_classes=(CollateralAssetClass.EQUITY,)
        ),
    )
    issues = validate_collateral_convention(bad)
    assert len(issues) == 6
    with pytest.raises(CollateralValidationError):
        ensure_valid_collateral_convention(bad)

    for symbol in collateral.__all__:
        assert hasattr(collateral, symbol)
