from datetime import date, datetime, timezone

import pytest

from commodex.core.calendar.periods.types import PricingPeriodContext
from commodex.core.calendar.types import UTCTimestamp


@pytest.fixture
def physical_metadata():
    known=UTCTimestamp(datetime(2026,12,1,tzinfo=timezone.utc))
    return dict(published_at=known,recorded_at=known,effective_from=date(2026,1,1))


@pytest.fixture
def physical_context():
    known=UTCTimestamp(datetime(2026,12,10,tzinfo=timezone.utc))
    return PricingPeriodContext(known,known,strict=False)
