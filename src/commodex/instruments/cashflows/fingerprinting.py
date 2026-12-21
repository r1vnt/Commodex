"""Strict separation between stable obligation identities and reproducible calculation/record fingerprints."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass

from .base import CashFlow
from .serialisation import serialise_amount, serialise_cashflow

__all__ = (
    "CashFlowFingerprintBundle",
    "stable_obligation_identity",
    "calculation_fingerprint",
    "record_fingerprint",
    "fingerprint_cashflow",
    "fingerprint_collection",
)


def _sha256_canonical(obj: object) -> str:
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def stable_obligation_identity(cashflow: CashFlow) -> str:
    """Stable canonical identity for the underlying contractual obligation.

    Remains invariant across projection updates, fixing resolutions, version increments,
    status transitions, and record amendments.
    """
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    core_identity = {
        "instrument_id": str(cashflow.instrument_id),
        "obligation_key": str(cashflow.obligation_id) if cashflow.obligation_id is not None else str(cashflow.cashflow_id),
        "leg_id": str(cashflow.leg_id) if cashflow.leg_id is not None else None,
        "cashflow_type": cashflow.cashflow_type.value,
        "currency": str(cashflow.currency),
        "accrual_start": cashflow.accrual_start.isoformat() if cashflow.accrual_start else None,
        "accrual_end": cashflow.accrual_end.isoformat() if cashflow.accrual_end else None,
    }
    return f"OBLID-{_sha256_canonical(core_identity)[:24]}"


def calculation_fingerprint(cashflow: CashFlow) -> str:
    """Reproducible SHA-256 fingerprint of the deterministic economic calculation outcome.

    Changes whenever the calculated amount, certainty, formula, inputs, assumptions, scenario,
    payment date, payer/receiver, components, or specification version changes — independent of
    operational record version or status transitions.
    """
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    calc_payload = {
        "obligation_identity": stable_obligation_identity(cashflow),
        "currency": str(cashflow.currency),
        "direction": cashflow.direction.value,
        "payment_date": cashflow.effective_payment_date.isoformat() if cashflow.effective_payment_date else None,
        "determination_date": cashflow.determination_date.isoformat() if cashflow.determination_date else None,
        "payer": cashflow.payer.party_id if cashflow.payer else None,
        "receiver": cashflow.receiver.party_id if cashflow.receiver else None,
        "amount": serialise_amount(cashflow.amount),
        "components": [
            {
                "component_id": c.component_id,
                "kind": c.kind.value,
                "amount": str(c.amount),
                "currency": str(c.currency),
                "direction": c.direction.value,
            }
            for c in cashflow.components
        ],
        "specification_version": (
            str(cashflow.metadata.source_specification_version)
            if cashflow.metadata.source_specification_version
            else None
        ),
    }
    return _sha256_canonical(calc_payload)


def record_fingerprint(cashflow: CashFlow) -> str:
    """Reproducible SHA-256 fingerprint of the complete versioned cashflow record including metadata and state."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    return _sha256_canonical(serialise_cashflow(cashflow))


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowFingerprintBundle:
    """Distinct stable obligation identity paired with calculation and record-version fingerprints."""

    obligation_identity: str
    calculation_fingerprint: str
    record_fingerprint: str
    version: int


def fingerprint_cashflow(cashflow: CashFlow) -> CashFlowFingerprintBundle:
    """Compute all three distinct identities/fingerprints for a :class:`CashFlow`."""
    return CashFlowFingerprintBundle(
        obligation_identity=stable_obligation_identity(cashflow),
        calculation_fingerprint=calculation_fingerprint(cashflow),
        record_fingerprint=record_fingerprint(cashflow),
        version=cashflow.version,
    )


def fingerprint_collection(cashflows: Sequence[CashFlow]) -> str:
    """Order-independent deterministic fingerprint across a set of cashflows."""
    per_cf = sorted(record_fingerprint(cf) for cf in cashflows)
    return _sha256_canonical(per_cf)
