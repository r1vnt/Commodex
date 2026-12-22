"""Convert a confirmed registry transfer without inferring retirement."""

from datetime import datetime
from decimal import Decimal

from ...observables.entitlements import EntitlementTransferObservation


def registry_transfer(data, source_id):
    fields = dict(data)
    fields.pop("instrument_id")
    fields["transferred_at"] = datetime.fromisoformat(fields["transferred_at"])
    fields["transferred_quantity"] = Decimal(fields["transferred_quantity"])
    return EntitlementTransferObservation(**fields, source_reference=source_id)
