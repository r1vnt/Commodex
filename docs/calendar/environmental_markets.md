# Environmental instruments and regulatory calendars

Environmental modules reuse the [shared operational engine](physical_markets.md) while requiring explicit scheme and vintage. Modules include [carbon_allowances](../../src/commodex/core/calendar/environmental_markets/carbon_allowances.py), `carbon_offsets`, `renewable_certificates`, `renewable_fuel_credits`, auction calendars and registry-calendar access.

Use the family module's `rule_id(market_id, scheme_id=..., vintage=...)` and matching `get_calendar(...)`. The canonical identity includes the environmental domain, family, market, scheme and vintage. These scopes must agree with the reference payload. A record from another programme or vintage must not serve as a convenient fallback.

| Distinction | Why it matters |
| --- | --- |
| Vintage versus issuance | Generation eligibility can precede issuance |
| Reporting versus compliance year | A deadline can fall outside the emissions period |
| Auction versus settlement | Bidding and transfer/payment have different calendars |
| Registry operation versus exchange trading | A market can trade when a registry is unavailable |
| Banking versus retirement/surrender | Eligibility and final use follow separate rules |

Supply versioned operations for allocation, verification, surrender, issuance, transfers, banking or other supported family vocabulary. A regulatory amendment needs its own applicability, publication precision and source evidence. Unknown legal timing cannot be converted into an assumed midnight or a generic annual deadline.

Registry-calendar access is separate from physical-energy or trading calendars. [Source verification](verification.md), permission to redistribute regulatory material and interpretation of a scheme are independent checks. The current domain framework supplies architectural support; it does not certify full coverage of EU ETS, UK ETS, RGGI, California or any other programme merely because that programme is an acquisition target.
