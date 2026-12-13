"""Unit tests for commodex.instruments.lifecycle.notices (Section 8)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
import pytest

from commodex.instruments.lifecycle.enums import CutoffType, LifecycleEventType
from commodex.instruments.lifecycle.notices import (
    NoticeBook,
    NoticeStatus,
    NoticeType,
    NoticeWindowSpec,
    accept_notice,
    confirm_first_notice,
    confirm_last_notice,
    create_assignment_notice,
    create_delivery_notice,
    create_documentary_notice,
    create_exercise_notice,
    create_force_majeure_notice,
    create_intention_to_deliver,
    create_loading_notice,
    create_nomination_notice,
    create_quality_notice,
    create_settlement_election_notice,
    create_shipment_notice,
    create_termination_notice,
    get_notice_deadline,
    get_notice_history,
    get_notice_window,
    get_pending_notices,
    is_notice_window_open,
    record_notice,
    reject_notice,
    schedule_first_notice,
    schedule_last_notice,
    validate_notice,
    withdraw_notice,
)


def test_section_8_3_notice_window_recording_acceptance_rejection_withdrawal_and_history() -> None:
    inst = "COMMODEX:CL:2027M06"
    fnd_ev = schedule_first_notice(instrument_id=inst, first_notice_date=date(2027, 5, 25))
    lnd_ev = schedule_last_notice(instrument_id=inst, last_notice_date=date(2027, 5, 28))
    assert fnd_ev.event_type is LifecycleEventType.FIRST_NOTICE
    assert lnd_ev.event_type is LifecycleEventType.LAST_NOTICE
    assert confirm_first_notice(instrument_id=inst, occurred_date=date(2027, 5, 25), source_id="ex").occurred_at == date(2027, 5, 25)
    assert confirm_last_notice(instrument_id=inst, occurred_date=date(2027, 5, 28), source_id="ex").occurred_at == date(2027, 5, 28)

    spec = NoticeWindowSpec(
        window_id="WIN.CL.2027M06.NOTICE",
        instrument_id=inst,
        start_at=date(2027, 5, 25),
        end_at=date(2027, 5, 28),
        cutoff_time=time(16, 0),
        timezone="UTC",
        cutoff_type=CutoffType.FIXED_UTC_TIME,
    )
    win = get_notice_window(spec)
    dl = get_notice_deadline(spec)
    assert win.start == date(2027, 5, 25) and win.end == date(2027, 5, 28)
    assert dl.is_date_only is False

    assert is_notice_window_open(spec, date(2027, 5, 24)) is False
    assert is_notice_window_open(spec, datetime(2027, 5, 28, 15, 30, tzinfo=UTC)) is True
    assert is_notice_window_open(spec, datetime(2027, 5, 28, 16, 5, tzinfo=UTC)) is False  # past 16:00 cutoff!

    book = NoticeBook(instrument_id=inst)

    # 1. Intention to deliver recorded within window -> accepted -> cannot be withdrawn after acceptance
    itd = create_intention_to_deliver(
        notice_id="N.ITD.1",
        instrument_id=inst,
        seller_id="SELLER_A",
        clearing_house_id="CLEAR_X",
        notice_at=datetime(2027, 5, 26, 10, 0, tzinfo=UTC),
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        delivery_location="CUSHING_HUB",
        grade_id="LIGHT_SWEET",
        warrant_or_receipt_ids=("WRT-001",),
        source_id="clearing_portal_export",
    )
    res_rec = record_notice(book, itd, window_spec=spec)
    book = res_rec.book
    assert len(get_pending_notices(book)) == 1

    res_acc = accept_notice(
        book,
        "N.ITD.1",
        accepted_at=datetime(2027, 5, 26, 11, 0, tzinfo=UTC),
        accepted_by="CLEAR_X",
        source_id="clearing_confirmation",
    )
    book = res_acc.book
    assert res_acc.notice.status is NoticeStatus.ACCEPTED
    assert res_acc.event.event_type is LifecycleEventType.NOTICE_ACCEPTANCE
    assert get_pending_notices(book) == ()
    assert len(get_notice_history(book, "N.ITD.1")) == 2  # recorded/pending -> accepted

    # Irrevocable once accepted
    with pytest.raises(ValueError, match="Cannot withdraw"):
        withdraw_notice(
            book,
            "N.ITD.1",
            withdrawn_at=datetime(2027, 5, 26, 12, 0, tzinfo=UTC),
            reason="Changed mind",
            withdrawn_by="SELLER_A",
            source_id="seller_ops",
        )

    # 2. Notice outside window rejected by validation during record_notice
    late_del = create_delivery_notice(
        notice_id="N.DEL.LATE",
        instrument_id=inst,
        issuer_id="SELLER_A",
        notice_at=datetime(2027, 5, 28, 17, 0, tzinfo=UTC),
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        delivery_location="CUSHING_HUB",
    )
    val_late = validate_notice(late_del, window_spec=spec)
    assert any(i.code == "LC_NOTICE_OUTSIDE_WINDOW" for i in val_late.issues)
    with pytest.raises(ValueError, match="LC_NOTICE_OUTSIDE_WINDOW"):
        record_notice(book, late_del, window_spec=spec)

    # 3. Record -> Reject with reason
    del2 = create_delivery_notice(
        notice_id="N.DEL.2",
        instrument_id=inst,
        issuer_id="SELLER_B",
        notice_at=datetime(2027, 5, 27, 9, 0, tzinfo=UTC),
        quantity=Decimal("500"),
        quantity_unit="bbl",
        delivery_location="INVALID_TERMINAL",
    )
    book = record_notice(book, del2, window_spec=spec).book
    rej = reject_notice(
        book,
        "N.DEL.2",
        rejected_at=datetime(2027, 5, 27, 10, 0, tzinfo=UTC),
        reason="Ineligible delivery terminal",
        rejected_by="CLEAR_X",
        source_id="clearing_feed",
    )
    book = rej.book
    assert rej.notice.status is NoticeStatus.REJECTED

    # 4. Record -> Withdraw before deadline succeeds; withdrawal after deadline rejected
    del3 = create_delivery_notice(
        notice_id="N.DEL.3",
        instrument_id=inst,
        issuer_id="SELLER_C",
        notice_at=datetime(2027, 5, 27, 9, 30, tzinfo=UTC),
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        delivery_location="CUSHING_HUB",
    )
    book = record_notice(book, del3, window_spec=spec).book
    with pytest.raises(ValueError, match="closed"):
        withdraw_notice(
            book,
            "N.DEL.3",
            withdrawn_at=datetime(2027, 5, 28, 16, 30, tzinfo=UTC),
            reason="Late cancel",
            withdrawn_by="SELLER_C",
            source_id="seller_ops",
            window_spec=spec,
        )
    wd = withdraw_notice(
        book,
        "N.DEL.3",
        withdrawn_at=datetime(2027, 5, 27, 11, 0, tzinfo=UTC),
        reason="Withdrawn before cutoff",
        withdrawn_by="SELLER_C",
        source_id="seller_ops",
        window_spec=spec,
    )
    assert wd.notice.status is NoticeStatus.WITHDRAWN


def test_section_8_2_all_specialised_notice_types() -> None:
    inst = "COMMODEX:OIL:CARGO1"
    assign = create_assignment_notice(
        notice_id="N.ASSIGN.1",
        instrument_id=inst,
        clearing_house_id="CLEAR_X",
        assigned_party_id="BUYER_A",
        notice_at=date(2027, 5, 26),
        quantity=Decimal("1000"),
        quantity_unit="bbl",
        related_notice_id="N.ITD.1",
    )
    assert assign.notice_type is NoticeType.ASSIGNMENT_NOTICE and assign.status is NoticeStatus.ASSIGNED

    elec = create_settlement_election_notice(
        notice_id="N.ELEC.1",
        instrument_id=inst,
        electing_party_id="BUYER_A",
        elected_method="cash",
        permitted_methods=("cash", "physical"),
        notice_at=date(2027, 5, 25),
    )
    assert elec.settlement_method == "cash"
    with pytest.raises(ValueError):
        create_settlement_election_notice(
            notice_id="N.ELEC.BAD",
            instrument_id=inst,
            electing_party_id="BUYER_A",
            elected_method="in_kind",
            permitted_methods=("cash", "physical"),
            notice_at=date(2027, 5, 25),
        )

    ex_n = create_exercise_notice(
        notice_id="N.EX.1",
        instrument_id=inst,
        holder_id="HOLDER_1",
        notice_at=datetime(2027, 5, 20, 15, 0, tzinfo=UTC),
        quantity=Decimal("10"),
    )
    term_n = create_termination_notice(
        notice_id="N.TERM.1",
        instrument_id=inst,
        issuer_id="PARTY_A",
        notice_at=date(2027, 4, 1),
        effective_at=date(2027, 4, 15),
        reason="Mutual early termination",
    )
    fm_n = create_force_majeure_notice(
        notice_id="N.FM.1",
        instrument_id=inst,
        issuer_id="SUPPLIER_1",
        notice_at=date(2027, 4, 5),
        reason="Export terminal pipeline outage",
    )
    doc_n = create_documentary_notice(
        notice_id="N.DOC.1",
        instrument_id=inst,
        issuer_id="SUPPLIER_1",
        notice_at=date(2027, 6, 12),
        document_references=("BL-2027-01", "COQ-2027-01"),
    )
    nom_n = create_nomination_notice(
        notice_id="N.NOM.1",
        instrument_id=inst,
        issuer_id="SHIPPER_1",
        notice_at=date(2027, 5, 31),
        quantity=Decimal("1000"),
        quantity_unit="MWh",
        delivery_location="TTF_VTP",
    )
    ship_n = create_shipment_notice(
        notice_id="N.SHIP.1",
        instrument_id=inst,
        issuer_id="SUPPLIER_1",
        notice_at=date(2027, 6, 1),
        delivery_location="ROTTERDAM",
        vessel_or_carrier="MT_SYNTHETIC",
    )
    load_n = create_loading_notice(
        notice_id="N.LOAD.1",
        instrument_id=inst,
        issuer_id="TERMINAL_OP",
        notice_at=date(2027, 6, 10),
        delivery_location="PORT_A",
    )
    qual_n = create_quality_notice(
        notice_id="N.QUAL.1",
        instrument_id=inst,
        issuer_id="INSPECTOR_1",
        notice_at=date(2027, 6, 11),
        grade_id="BRENT_SYNTH",
        compliant=True,
        document_references=("ASSAY-01",),
    )

    for n in (assign, elec, ex_n, term_n, fm_n, doc_n, nom_n, ship_n, load_n, qual_n):
        assert validate_notice(n).is_valid is True
    assert fm_n.payload["requires_contractual_resolution"] is True
    assert validate_notice(doc_n, required_documents=("BL-2027-01", "COQ-2027-01")).is_valid is True
    assert validate_notice(doc_n, required_documents=("MISSING_DOC",)).is_valid is False
