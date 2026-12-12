# Physical, environmental and organised calendars

Domain modules interpret caller-supplied operations through `physical_markets.base.PhysicalMarketRegistry` and `ReferenceLedger`. They do not supply universal market dates. Rules retain market, commodity, location, timezone and source resolution. Searches and materialisation are bounded.

| Domain | Vocabulary examples | Required distinctions |
| --- | --- | --- |
| Physical | Delivery, nomination, loading, laycan, inspection, harvest, procurement and auctions | Geography, terminal/operator, commodity and negotiated terms |
| Environmental | Compliance, allocation, verification, surrender, issuance, transfers, banking and retirement | Scheme, instrument, vintage, reporting year and effective regulation |
| Organised | Electricity/gas gates, freight, weather and water events | Operator, product, underlying benchmark and operational window |

Family modules expose `get_calendar(...)`, `rule_id(...)` and `SUPPORTED_OPERATIONS`. Supply a `PhysicalMarketRegistry`, `on_date`, `as_of` and the family-specific scope. Environmental modules also require `scheme_id` and `vintage`. Keep water operations distinct from water entitlements and a credit vintage distinct from issuance or retirement date.

Energy delivery and nominations reuse `physical.power_delivery`, `physical.gas_days` and `physical.nominations`. The operational framework does not replace those interval engines. Commercial price, quality and volumetric conversion assumptions remain outside calendar rules.

Agriculture, nuclear, forestry, seafood and other specialised families declare a vocabulary for supplied conventions. They do not establish a global harvest season, fuel-cycle date or regulatory deadline. A regulatory notice can represent an amendment without certifying its interpretation or legal applicability.
