# Organised and alternative market operations

The `organised_markets` families include [electricity](../../src/commodex/core/calendar/organised_markets/electricity.py), natural gas, freight, weather and water. They reuse `PhysicalMarketRegistry` with `domain='organised'` and family-specific operation vocabulary. Supply a caller-owned ledger and matching `rule_id`; the namespace prevents an organised-market rule from becoming a physical-operating rule accidentally.

Electricity and gas operations may involve gate closure, nomination, auctions, delivery or settlement. An operator's gate must be represented as its own deadline/window with timezone and eligible-day basis. Neither a delivery interval nor exchange closing time is automatically that gate.

Weather supports calendar vocabulary for observation, degree-day periods, rainfall, station reporting, publication, final observation and settlement. These define temporal eligibility; meteorological values and payoff calculations remain outside the calendar package. Station geography, observation period and publication availability require explicit evidence.

Freight contracts need benchmark observation/publication rules and distinct settlement terms. Water operational dates and entitlement periods must retain their own market/location scope. Reusing the common engine does not make different operators or programmes interchangeable.

Use `get_calendar(..., on_date=..., as_of=..., recorded_as_of=...)` for point-in-time rules and bounded `generate_schedule`/event queries for output. Preserve source resolutions with every generated event. Missing operations fail explicitly instead of being inferred from the family name. See [physical engine contracts](physical_markets.md), [benchmark calendars](benchmark_calendars.md) and [supported products](supported_products.md) for the required independent inputs and evidence boundary.
