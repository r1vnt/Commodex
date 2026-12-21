"""Unit tests for the common immutable CashFlow representation and core supporting types."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    AgreementId,
    AgreementReference,
    AmountCertainty,
    CashFlow,
    CashFlowAmount,
    CashFlowComponent,
    CashFlowComponentKind,
    CashFlowDirection,
    CashFlowId,
    CashFlowMetadata,
    CashFlowProducerProtocol,
    CashFlowReference,
    CashFlowStatus,
    CashFlowType,
    ClearingHouseId,
    CommodityId,
    CurrencyCode,
    DateWindow,
    InstrumentId,
    InvoiceId,
    InvoiceReference,
    LegId,
    LifecycleEventId,
    LocationId,
    Money,
    NettingEligibility,
    ObligationId,
    PartyReference,
    PayoffReference,
    ProductId,
    RevisionLink,
    SettlementId,
    SettlementMethod,
    SettlementReference,
    SpecificationVersion,
    TradeId,
    TransactionId,
    VenueId,
    apply_direction,
    direction_from_signed_amount,
    is_active_status,
    is_payable_status,
    is_settled_status,
    is_terminal_status,
    reverse_direction,
    sign_for_direction,
)


def _sample_cashflow(**overrides: object) -> CashFlow:
    base: dict[str, object] = {
        "cashflow_id": CashFlowId("CF-2026-0001"),
        "instrument_id": InstrumentId("INST-SWAP-WTI-2026Q1"),
        "cashflow_type": CashFlowType.SWAP_SETTLEMENT,
        "amount": CashFlowAmount.known(Decimal("125000.50"), "USD"),
        "currency": CurrencyCode("USD"),
        "direction": CashFlowDirection.RECEIVE,
        "payment_date": date(2026, 2, 5),
        "determination_date": date(2026, 1, 31),
        "accrual_start": date(2026, 1, 1),
        "accrual_end": date(2026, 1, 31),
        "payer": PartyReference(party_id="PARTY-COUNTERPARTY", role="payer"),
        "receiver": PartyReference(party_id="PARTY-DESK", role="receiver"),
        "leg_id": LegId("LEG-FLOAT"),
        "obligation_id": ObligationId("OBL-2026-01"),
        "payoff_reference": PayoffReference(
            payoff_id="PO-WTI-AVG-202601",
            payoff_type="fixed_floating",
            currency="USD",
        ),
        "lifecycle_event_id": LifecycleEventId("EV-FIX-20260131"),
        "settlement_reference": SettlementReference(
            settlement_id=SettlementId("STL-2026-001"),
            settlement_system="WIRE",
            clearing_house_id=ClearingHouseId("CH-EXAMPLE"),
            venue_id=VenueId("VEN-EXAMPLE"),
        ),
    }
    base.update(overrides)
    return CashFlow(**base)  # type: ignore[arg-type]


class TestCashFlowCoreRepresentation:
    def test_construct_full_cashflow_with_rich_metadata(self) -> None:
        calc_ts = datetime(2026, 1, 31, 18, 30, tzinfo=timezone.utc)
        metadata = CashFlowMetadata(
            trade_id=TradeId("TRD-9001"),
            transaction_id=TransactionId("TXN-9001-A"),
            commodity_id=CommodityId("CRUDE_OIL_WTI"),
            product_id=ProductId("PROD-WTI-SWAP"),
            clearing_house_id=ClearingHouseId("CH-EXAMPLE"),
            settlement_venue_id=VenueId("VEN-EXAMPLE"),
            delivery_location_id=LocationId("LOC-CUSHING"),
            delivery_period=DateWindow(date(2026, 1, 1), date(2026, 1, 31)),
            invoice_reference=InvoiceReference(
                invoice_id=InvoiceId("INV-2026-0100"),
                invoice_kind="final",
                line_item_id="LINE-1",
                external_invoice_number="EXT-INV-100",
            ),
            payment_window=DateWindow(date(2026, 2, 1), date(2026, 2, 10)),
            original_payment_date=date(2026, 2, 7),
            adjusted_payment_date=date(2026, 2, 9),
            pricing_period=DateWindow(date(2026, 1, 1), date(2026, 1, 31)),
            fixing_period=DateWindow(date(2026, 1, 2), date(2026, 1, 30)),
            netting_eligibility=NettingEligibility.PAYMENT_ONLY,
            agreement_reference=AgreementReference(
                agreement_id=AgreementId("AGR-ISDA-2002-01"),
                agreement_type="ISDA",
                version="2002",
            ),
            settlement_method=SettlementMethod.CASH_WIRE,
            calculated_at=calc_ts,
            revision=RevisionLink(
                prior_cashflow_id=CashFlowId("CF-2026-0000"),
                revision_reason="provisional_to_final",
            ),
            source_specification_version=SpecificationVersion("1.2.0"),
            tags=frozenset({"energy", "january"}),
            attributes={"desk": "crude_swaps", "priority": 1},
        )
        cf = _sample_cashflow(metadata=metadata)

        assert cf.cashflow_id == CashFlowId("CF-2026-0001")
        assert cf.instrument_id == InstrumentId("INST-SWAP-WTI-2026Q1")
        assert cf.currency == CurrencyCode("USD")
        assert cf.version == 1
        assert cf.signed_amount == Decimal("125000.50")
        assert cf.money == Money(Decimal("125000.50"), CurrencyCode("USD"))
        assert cf.effective_payment_date == date(2026, 2, 9)
        assert cf.is_resolved is True
        assert cf.is_zero is False
        assert cf.is_active is True
        assert cf.is_payable is True
        assert cf.is_settled is False
        assert cf.is_terminal is False
        assert cf.metadata.trade_id == TradeId("TRD-9001")
        assert cf.metadata.delivery_period is not None
        assert cf.metadata.delivery_period.contains(date(2026, 1, 15))
        assert cf.metadata.calculated_at == calc_ts
        assert cf.metadata.attributes["desk"] == "crude_swaps"
        with pytest.raises(TypeError):
            cf.metadata.attributes["desk"] = "mutated"  # type: ignore[index]

    def test_cashflow_is_immutable(self) -> None:
        cf = _sample_cashflow()
        with pytest.raises(FrozenInstanceError):
            cf.version = 2  # type: ignore[misc]

    def test_effective_payment_date_falls_back_to_payment_date(self) -> None:
        cf = _sample_cashflow(payment_date=date(2026, 2, 5))
        assert cf.effective_payment_date == date(2026, 2, 5)

    def test_pay_direction_produces_negative_signed_amount_and_money(self) -> None:
        cf = _sample_cashflow(direction=CashFlowDirection.PAY)
        assert cf.signed_amount == Decimal("-125000.50")
        assert cf.money == Money(Decimal("-125000.50"), CurrencyCode("USD"))

    def test_typed_components_for_physical_decomposition(self) -> None:
        components = (
            CashFlowComponent(
                component_id="base_cargo",
                kind=CashFlowComponentKind.BASE_AMOUNT,
                amount=Decimal("4500000"),
                currency=CurrencyCode("USD"),
                direction=CashFlowDirection.PAY,
                description="50,000 bbl crude cargo base value",
            ),
            CashFlowComponent(
                component_id="sulphur_penalty",
                kind=CashFlowComponentKind.QUALITY_ADJUSTMENT,
                amount=Decimal("12500"),
                currency=CurrencyCode("USD"),
                direction=CashFlowDirection.RECEIVE,
                description="Sulphur quality discount",
            ),
            CashFlowComponent(
                component_id="freight_charge",
                kind=CashFlowComponentKind.FREIGHT,
                amount=Decimal("85000"),
                currency=CurrencyCode("USD"),
                direction=CashFlowDirection.PAY,
                taxable=False,
            ),
        )
        cf = _sample_cashflow(
            cashflow_type=CashFlowType.COMMODITY_PAYMENT,
            amount=CashFlowAmount.known(Decimal("4572500"), "USD"),
            direction=CashFlowDirection.PAY,
            components=components,
        )
        assert len(cf.components) == 3
        component_net = sum((c.signed_amount for c in cf.components), Decimal("0"))
        assert component_net == cf.signed_amount
        assert cf.components[1].money == Money(Decimal("12500"), CurrencyCode("USD"))

    def test_duplicate_component_id_rejected(self) -> None:
        dup = CashFlowComponent(
            component_id="fee_1",
            kind=CashFlowComponentKind.FEE,
            amount=Decimal("100"),
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.PAY,
        )
        with pytest.raises(ValueError, match="Duplicate CashFlowComponent"):
            _sample_cashflow(components=(dup, dup))

    def test_to_reference_returns_base_cashflow_reference(self) -> None:
        cf = _sample_cashflow()
        ref = cf.to_reference()
        assert isinstance(ref, CashFlowReference)
        assert ref.cashflow_id == "CF-2026-0001"
        assert ref.currency == "USD"
        assert ref.direction == "receive"
        assert ref.is_contingent is False

        contingent_cf = _sample_cashflow(
            amount=CashFlowAmount(
                value=None,
                currency=CurrencyCode("USD"),
                certainty=AmountCertainty.CONTINGENT,
                unresolved_reason="barrier_not_yet_evaluated",
            ),
            status=CashFlowStatus.UNRESOLVED,
        )
        assert contingent_cf.to_reference().is_contingent is True

    def test_immutable_with_status_components_and_revision(self) -> None:
        original = _sample_cashflow(status=CashFlowStatus.PROVISIONAL)
        revised_ts = datetime(2026, 2, 3, 12, 0, tzinfo=timezone.utc)
        revised = original.with_revision(
            new_cashflow_id=CashFlowId("CF-2026-0001-R1"),
            amount=CashFlowAmount.known(Decimal("126400.00"), "USD"),
            status=CashFlowStatus.CONFIRMED,
            revision_reason="final_assay_received",
            calculated_at=revised_ts,
        )

        # Original untouched
        assert original.version == 1
        assert original.status is CashFlowStatus.PROVISIONAL
        assert original.signed_amount == Decimal("125000.50")
        assert original.metadata.revision is None

        # Revised linked and incremented
        assert revised.cashflow_id == CashFlowId("CF-2026-0001-R1")
        assert revised.version == 2
        assert revised.status is CashFlowStatus.CONFIRMED
        assert revised.signed_amount == Decimal("126400.00")
        assert revised.metadata.calculated_at == revised_ts
        assert revised.metadata.revision is not None
        assert revised.metadata.revision.prior_cashflow_id == original.cashflow_id
        assert revised.metadata.revision.revision_reason == "final_assay_received"

        settled = revised.with_status(CashFlowStatus.SETTLED)
        assert settled.is_settled is True
        assert settled.is_terminal is True
        assert revised.status is CashFlowStatus.CONFIRMED

        with_comp = revised.with_components(
            (
                CashFlowComponent(
                    component_id="adj",
                    kind=CashFlowComponentKind.TRUE_UP,
                    amount=Decimal("1399.50"),
                    currency=CurrencyCode("USD"),
                    direction=CashFlowDirection.RECEIVE,
                ),
            )
        )
        assert len(with_comp.components) == 1
        assert len(revised.components) == 0

    def test_cashflow_producer_protocol(self) -> None:
        class _DummyProducer:
            def produce_cashflows(self) -> tuple[CashFlow, ...]:
                return (_sample_cashflow(),)

        producer = _DummyProducer()
        assert isinstance(producer, CashFlowProducerProtocol)
        assert len(producer.produce_cashflows()) == 1


class TestZeroVsUnresolvedAndMoneyArithmetic:
    def test_known_zero_distinct_from_unresolved(self) -> None:
        known_zero = _sample_cashflow(
            amount=CashFlowAmount.known(Decimal("0"), "USD"),
            status=CashFlowStatus.CONFIRMED,
        )
        unresolved = _sample_cashflow(
            amount=CashFlowAmount.unresolved("USD", reason="awaiting_monthly_average"),
            status=CashFlowStatus.UNRESOLVED,
        )

        assert known_zero.is_resolved is True
        assert known_zero.is_zero is True
        assert known_zero.signed_amount == Decimal("0")
        assert known_zero.money == Money(Decimal("0"), CurrencyCode("USD"))

        assert unresolved.is_resolved is False
        assert unresolved.is_zero is False
        assert unresolved.signed_amount is None
        assert unresolved.money is None
        assert unresolved.amount.unresolved_reason == "awaiting_monthly_average"

    def test_none_value_rejected_for_known_certainty(self) -> None:
        with pytest.raises(ValueError, match="cannot be None"):
            CashFlowAmount(value=None, currency=CurrencyCode("USD"), certainty=AmountCertainty.KNOWN)

    def test_negative_magnitude_rejected_in_cashflow_amount(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            CashFlowAmount.known(Decimal("-10"), "USD")

    def test_exact_money_arithmetic_and_cross_currency_rejection(self) -> None:
        m1 = Money(Decimal("100.25"), CurrencyCode("USD"))
        m2 = Money(Decimal("49.75"), CurrencyCode("USD"))
        eur = Money(Decimal("50.00"), CurrencyCode("EUR"))

        assert m1 + m2 == Money(Decimal("150.00"), CurrencyCode("USD"))
        assert m1 - m2 == Money(Decimal("50.50"), CurrencyCode("USD"))
        assert -m1 == Money(Decimal("-100.25"), CurrencyCode("USD"))
        assert abs(-m1) == m1
        assert m1.scale(Decimal("2")) == Money(Decimal("200.50"), CurrencyCode("USD"))

        with pytest.raises(ValueError, match="different currencies"):
            _ = m1 + eur
        with pytest.raises(ValueError, match="different currencies"):
            _ = m1 - eur
        with pytest.raises(TypeError, match="float"):
            Money(100.25, CurrencyCode("USD"))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="finite"):
            Money(Decimal("NaN"), CurrencyCode("USD"))


class TestValidationDirectionAndStatus:
    def test_currency_mismatch_between_cashflow_and_amount_rejected(self) -> None:
        with pytest.raises(ValueError, match="does not match"):
            _sample_cashflow(
                currency=CurrencyCode("EUR"),
                amount=CashFlowAmount.known(Decimal("100"), "USD"),
            )

    def test_accrual_end_before_start_rejected(self) -> None:
        with pytest.raises(ValueError, match="precede"):
            _sample_cashflow(accrual_start=date(2026, 2, 1), accrual_end=date(2026, 1, 31))

    def test_invalid_version_rejected(self) -> None:
        with pytest.raises(ValueError, match="version"):
            _sample_cashflow(version=0)
        with pytest.raises(ValueError, match="version"):
            _sample_cashflow(version=True)  # type: ignore[arg-type]

    def test_invalid_currency_code_rejected(self) -> None:
        with pytest.raises(ValueError, match="3-letter"):
            CurrencyCode("US")
        with pytest.raises(ValueError, match="3-letter"):
            CurrencyCode("US1")
        assert CurrencyCode("eur") == CurrencyCode("EUR")

    def test_naive_calculated_at_rejected(self) -> None:
        with pytest.raises((ValueError, TypeError)):
            CashFlowMetadata(calculated_at=datetime(2026, 1, 31, 12, 0))

    def test_direction_helpers(self) -> None:
        assert sign_for_direction(CashFlowDirection.RECEIVE) == Decimal("1")
        assert sign_for_direction(CashFlowDirection.PAY) == Decimal("-1")
        assert sign_for_direction(CashFlowDirection.NEUTRAL) == Decimal("0")
        assert reverse_direction(CashFlowDirection.RECEIVE) is CashFlowDirection.PAY
        assert reverse_direction(CashFlowDirection.PAY) is CashFlowDirection.RECEIVE
        assert reverse_direction(CashFlowDirection.NEUTRAL) is CashFlowDirection.NEUTRAL
        assert direction_from_signed_amount(Decimal("5")) is CashFlowDirection.RECEIVE
        assert direction_from_signed_amount(Decimal("-5")) is CashFlowDirection.PAY
        assert direction_from_signed_amount(Decimal("0")) is CashFlowDirection.NEUTRAL
        assert apply_direction(Decimal("50"), CashFlowDirection.PAY) == Decimal("-50")

    def test_status_predicates(self) -> None:
        assert is_active_status(CashFlowStatus.CONFIRMED) is True
        assert is_payable_status(CashFlowStatus.SCHEDULED) is True
        assert is_settled_status(CashFlowStatus.SETTLED) is True
        assert is_terminal_status(CashFlowStatus.CANCELLED) is True
        assert is_active_status(CashFlowStatus.SUPERSEDED) is False
        assert is_payable_status(CashFlowStatus.PROJECTED) is False
