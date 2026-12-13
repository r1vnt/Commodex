from datetime import date, time
from decimal import Decimal

import pytest

from commodex.core.calendar.enums import BusinessDayConvention
from commodex.core.conventions import contract
from commodex.core.conventions.contract import (
    ContractContext,
    ContractConvention,
    ContractExtensionConvention,
    ContractOptionalityConvention,
    ContractSizeConvention,
    ContractValidationError,
    DeliveryOptionalityRule,
    ExerciseMethod,
    ExerciseOutcomeType,
    ExerciseStyle,
    ExerciseStyleConvention,
    ExpiryRuleType,
    ExpiryTreatmentConvention,
    ExtensionType,
    LifecycleTermsConvention,
    MakeUpPricingBasis,
    MakeUpRightsRule,
    NoticeDayCountUnit,
    NoticeRule,
    NoticeTermsConvention,
    NoticeType,
    OptionHolder,
    QualityOptionalityRule,
    QuantityOptionalityRule,
    SwingPeriodUnit,
    SwingRightsRule,
    TakeOrPayRule,
    TakeOrPayShortfallTreatment,
    TerminationConvention,
    TerminationRight,
    TerminationTriggerType,
    american_exercise,
    bermudan_exercise,
    cash_exercise_outcome,
    default_termination_convention,
    ensure_valid_contract_convention,
    european_exercise,
    futures_exercise_outcome,
    physical_exercise_outcome,
    validate_contract_convention,
)
from commodex.core.conventions.enums import ConventionFamily


def test_exercise_styles_methods_and_outcomes():
    eu = european_exercise(
        method=ExerciseMethod.AUTOMATIC,
        expiry_date=date(2026, 6, 19),
        cutoff_time=time(14, 30),
        timezone="America/New_York",
        automatic_exercise_threshold=Decimal("0.01"),
    )
    assert eu.style is ExerciseStyle.EUROPEAN
    assert eu.method is ExerciseMethod.AUTOMATIC
    assert eu.is_eligible_exercise_date(date(2026, 6, 19)) is True
    assert eu.is_eligible_exercise_date(date(2026, 6, 18)) is False

    am = american_exercise(
        method=ExerciseMethod.MANUAL,
        start_date=date(2026, 1, 1),
        end_date=date(2026, 6, 19),
        partial_exercise_permitted=True,
    )
    assert am.style is ExerciseStyle.AMERICAN
    assert am.is_eligible_exercise_date(date(2026, 3, 15)) is True
    assert am.is_eligible_exercise_date(date(2026, 6, 20)) is False

    berm = bermudan_exercise(
        [date(2026, 3, 15), date(2026, 6, 15), date(2026, 9, 15)],
        method=ExerciseMethod.CONDITIONAL,
    )
    assert berm.style is ExerciseStyle.BERMUDAN
    assert berm.is_eligible_exercise_date(date(2026, 6, 15)) is True
    assert berm.is_eligible_exercise_date(date(2026, 4, 15)) is False

    cash_out = cash_exercise_outcome(settlement_currency="USD", settlement_convention_id="CASH-STD")
    phys_out = physical_exercise_outcome(delivery_convention_id="FOB-ROTTERDAM")
    fut_out = futures_exercise_outcome("CME-CL-2026N", position_ratio=Decimal("1"))

    assert cash_out.outcome_type is ExerciseOutcomeType.CASH_PAYMENT
    assert cash_out.creates_underlying_position is False
    assert phys_out.outcome_type is ExerciseOutcomeType.PHYSICAL_OBLIGATION
    assert phys_out.creates_underlying_position is False
    assert fut_out.outcome_type is ExerciseOutcomeType.FUTURES_POSITION
    assert fut_out.creates_underlying_position is True


def test_contract_size_expiry_notices_termination_and_extension():
    size = ContractSizeConvention(
        contract_size=Decimal("1000"),
        unit="bbl",
        contract_multiplier=Decimal("1"),
        minimum_contract_increment=Decimal("1"),
    )
    assert size.notional_quantity(5) == Decimal("5000")
    assert size.is_valid_contract_count(Decimal("2.5")) is False
    with pytest.raises(TypeError):
        ContractSizeConvention(contract_size=1000.0, unit="bbl")  # type: ignore[arg-type]

    expiry = ExpiryTreatmentConvention(
        rule_type=ExpiryRuleType.RELATIVE_TO_DELIVERY_MONTH,
        calendar_id="CME_NYMEX",
        cutoff_time=time(14, 30),
        timezone="America/New_York",
        business_day_convention=BusinessDayConvention.PRECEDING,
        anchor_reference="delivery_month_25th",
        offset_days=-3,
        offset_unit=NoticeDayCountUnit.BUSINESS_DAYS,
    )

    fnd_rule = NoticeRule(
        notice_type=NoticeType.FIRST_NOTICE,
        notice_period=2,
        unit=NoticeDayCountUnit.BUSINESS_DAYS,
        anchor_reference="delivery_month_start",
        calendar_id="CME_NYMEX",
        required_sender=OptionHolder.SELLER,
    )
    notices = NoticeTermsConvention(
        rules=(fnd_rule,),
        first_notice_reference="CME_CL_FND",
        last_notice_reference="CME_CL_LND",
    )
    assert notices.rules_for(NoticeType.FIRST_NOTICE) == (fnd_rule,)

    term = default_termination_convention(
        allow_mutual_termination=True,
        allow_contractual_early_termination=True,
        settlement_convention_id="EARLY-TERM-CASH",
    )
    assert term.supports_trigger(TerminationTriggerType.MATURITY) is True
    assert term.supports_trigger(TerminationTriggerType.MUTUAL_TERMINATION) is True
    assert term.supports_trigger(TerminationTriggerType.CONTRACTUAL_EARLY_TERMINATION) is True
    assert term.rights_for(TerminationTriggerType.MUTUAL_TERMINATION)[0].requires_mutual_consent is True

    ext = ContractExtensionConvention(
        extension_type=ExtensionType.EVERGREEN,
        extension_tenor="1Y",
        notice_rule=NoticeRule(
            notice_type=NoticeType.EXTENSION_NOTICE,
            notice_period=90,
            unit=NoticeDayCountUnit.CALENDAR_DAYS,
            anchor_reference="renewal_date",
        ),
    )

    lc = LifecycleTermsConvention(
        expiry=expiry,
        notice_terms=notices,
        termination=term,
        extension=ext,
        calendar_id="CME_NYMEX",
    )

    conv = ContractConvention(
        convention_id="GAS-SUPPLY-LIFECYCLE",
        version="1",
        contract_size=size,
        lifecycle=lc,
    )
    assert conv.family is ConventionFamily.CONTRACT
    assert conv.effective_expiry == expiry
    assert conv.effective_termination == term
    assert conv.effective_extension == ext
    assert ensure_valid_contract_convention(conv) is conv

    ctx = ContractContext(contract_id="C-1", commodity="crude_oil", as_of=date(2026, 6, 1))
    conv_ctx = ctx.to_convention_context()
    assert conv_ctx.commodity_id == "crude_oil"
    assert conv_ctx.effective_date == date(2026, 6, 1)
    assert conv_ctx.contract_spec["contract_id"] == "C-1"


def test_optionality_quantity_delivery_quality_top_makeup_and_swing():
    qty_opt = QuantityOptionalityRule(
        option_holder=OptionHolder.BUYER,
        nominal_quantity=Decimal("50000"),
        quantity_unit="tonne",
        minimum_fraction=Decimal("0.90"),
        maximum_fraction=Decimal("1.10"),
    )
    assert qty_opt.effective_bounds() == (Decimal("45000.00"), Decimal("55000.00"))

    deliv_opt = DeliveryOptionalityRule(
        option_holder=OptionHolder.SELLER,
        primary_location="ARA-ROTTERDAM",
        alternative_locations=("ANTWERP", "AMSTERDAM"),
        primary_period_reference="2026-07",
        alternative_period_references=("2026-08",),
        location_differential_reference="DIFF-ARA-LOC",
    )

    qual_opt = QualityOptionalityRule(
        option_holder=OptionHolder.SELLER,
        base_grade="BRENT_DTD",
        substitute_grades=("FORTIES", "OSEBERG", "EKOFISK", "TROLL", "WTI_MIDLAND"),
        adjustment_reference="PLATTS-QUALITY-DE-ESCALATOR",
    )
    assert qual_opt.is_permitted_grade("FORTIES") is True
    assert qual_opt.is_permitted_grade("DUBAI") is False

    top = TakeOrPayRule(
        minimum_take_fraction=Decimal("0.85"),
        contract_quantity_reference="ACQ",
        quantity_unit="MMBtu",
        period_unit=SwingPeriodUnit.ANNUAL,
        shortfall_treatment=TakeOrPayShortfallTreatment.COMBINED_PAYMENT_AND_MAKE_UP,
        make_up_enabled=True,
    )
    assert top.minimum_take_for(Decimal("1000000")) == Decimal("850000.00")
    assert top.shortfall_quantity(Decimal("800000"), Decimal("1000000")) == Decimal("50000.00")
    assert top.shortfall_quantity(Decimal("900000"), Decimal("1000000")) == Decimal("0")

    makeup = MakeUpRightsRule(
        carry_forward_periods=3,
        period_unit=SwingPeriodUnit.ANNUAL,
        maximum_makeup_fraction_per_period=Decimal("0.15"),
        pricing_basis=MakeUpPricingBasis.PRICE_DIFFERENTIAL_TRUE_UP,
    )

    swing = SwingRightsRule(
        quantity_unit="MMBtu",
        option_holder=OptionHolder.BUYER,
        period_unit=SwingPeriodUnit.DAILY,
        aggregate_period_unit=SwingPeriodUnit.ANNUAL,
        base_period_quantity=Decimal("10000"),
        min_period_quantity=Decimal("7000"),
        max_period_quantity=Decimal("12000"),
        min_aggregate_quantity=Decimal("3000000"),
        max_aggregate_quantity=Decimal("4000000"),
        max_up_swings=30,
        max_down_swings=30,
    )
    assert swing.is_period_quantity_within_bounds(Decimal("11500")) is True
    assert swing.is_period_quantity_within_bounds(Decimal("13000")) is False
    assert swing.is_aggregate_quantity_within_bounds(Decimal("3500000")) is True
    assert swing.is_aggregate_quantity_within_bounds(Decimal("2500000")) is False

    opt_bundle = ContractOptionalityConvention(
        quantity_optionality=qty_opt,
        delivery_optionality=deliv_opt,
        quality_optionality=qual_opt,
        take_or_pay=top,
        make_up_rights=makeup,
        swing_rights=swing,
    )
    conv = ContractConvention(
        convention_id="LNG-SPA-OPT",
        version="1",
        optionality=opt_bundle,
    )
    assert validate_contract_convention(conv) == ()


def test_validation_catches_inconsistent_rules_and_exports_exist():
    # Missing exercise outcome + Bermudan without dates/ref + conditional without condition
    bad = ContractConvention(
        convention_id="BAD-OPT",
        version="1",
        exercise_style=ExerciseStyleConvention(
            style=ExerciseStyle.BERMUDAN,
            method=ExerciseMethod.CONDITIONAL,
        ),
        extension=ContractExtensionConvention(extension_type=ExtensionType.AUTO_RENEWAL),
        optionality=ContractOptionalityConvention(
            take_or_pay=TakeOrPayRule(minimum_take_fraction=Decimal("0.8"), make_up_enabled=True),
        ),
    )
    issues = validate_contract_convention(bad)
    assert len(issues) == 5
    with pytest.raises(ContractValidationError):
        ensure_valid_contract_convention(bad)

    # Futures outcome without underlying reference
    bad_fut = ContractConvention(
        convention_id="BAD-FUT-OPT",
        version="1",
        exercise_style=european_exercise(),
        exercise_outcome=contract.ExerciseOutcomeConvention(
            outcome_type=ExerciseOutcomeType.FUTURES_POSITION,
        ),
    )
    assert any("underlying_contract_reference" in msg for msg in validate_contract_convention(bad_fut))

    # Public API check
    for symbol in contract.__all__:
        assert hasattr(contract, symbol)
