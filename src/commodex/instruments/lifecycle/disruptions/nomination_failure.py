"""Preserve the operator rejection pending a separately submitted revision."""

from ..nominations.rejection import reject_nomination
from ...specifications.identifiers import _text


def record_nomination_failure(state, *, nomination_id, rejected_at, source_id,
                              evidence_reference, reason, rejecting_party_id=None):
    return reject_nomination(
        state, nomination_id=nomination_id, rejected_at=rejected_at, source_id=source_id,
        reason=reason, rejecting_party_id=rejecting_party_id,
        evidence_reference=_text(evidence_reference, "evidence_reference"),
    )
