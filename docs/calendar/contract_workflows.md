# Contract and session conventions

Use the activity's eligibility calendar: trading, pricing, delivery, clearing and payment can differ. `BusinessDayCalendar` is a static weekmask/holiday model. A static calendar does not create historical source evidence. Versioned calendars and historical handles retain publication and amendment context.

Following, preceding and modified-following adjustments specify how an ineligible date moves. A business-day displacement differs from a calendar-day displacement. Declare the adjustment, offset basis and calendar identity. Calendar composition also needs explicit union/intersection semantics and retained component versions.

Sessions retain timezone, opening/closing dates, permissions and trading-date attribution. Overnight intervals can cross a civil-day boundary and still belong to one trading date. Maintenance, auctions and settlement windows are separate intervals. Close-only amendments should preserve regular opening times. Delivery-relative sessions use supplied delivery/expiry/notice anchors and explicit elapsed or calendar/business-day offsets.

Use `contract_cycles` for an explicitly listed chain and `resolve_pricing_period` for relative tenor resolution. Relative inputs such as `M1` and `D+2` require `reference_timestamp`; `as_of` is the information cut-off. Listed prompts require eligible listings and a declared profile.

`contract_dates.get_contract_lifecycle` evaluates a dependency graph of contractual events. Last trade, notice, delivery, exercise, expiry and payment remain distinct. A date-only event does not establish its cutoff clock. Select venue entity, product, effective version, holiday basis and applicable contract month explicitly. CME Group venues and ICE entities have distinct calendars.

The `prompts` package supports supplied prompt conventions and substitutes. LME-style daily, weekly and monthly eligibility requires the relevant business-day rules and published substitutions. An ordinary weekday is not proof of a valid prompt.

Rolling is a position or curve-selection decision. Keep its triggers and adjustment policies separate from contractual expiry. Retain eligible contract identity, lifecycle version and reference timestamp with a curve node. A later amendment requires an explicit rebuild at a new cut-off.

See the [quickstart](quickstart.md) for the public relative-contract-to-lifecycle route and the [support manifest](../../src/commodex/core/calendar/reference_data/manifests/coverage.json) for source-checked scope.
