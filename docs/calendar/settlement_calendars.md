# Settlement and payment conventions

Use `settlement_calendars.resolve_payment_date` with a named `SettlementRuleSpec` or explicit contractual terms and a matching payment calendar. Invoice and periodic-swap convenience routes also require contractual terms; examples do not establish production conventions.

Anchor selection is contractual. End of delivery month, end of contractual delivery period, last eligible delivery day, final scheduled fixing and actual publication can give different dates. A caller-supplied anchor must agree with a versioned rule. Final scheduled fixing uses the documented schedule ordering key, not an arbitrary last tuple element. Actual-publication anchors retain timestamps until information availability is checked, then derive the date in the required anchor timezone.

A fixing summary must be compatible with the settlement cut-off. Publication after `as_of` cannot support an earlier calculation. Calendar identity must match the rule, and each historical dependency must receive the applicable public and ingestion cut-offs.

For replay, supply `recorded_as_of` and a versioned payment calendar such as `CalendarVersionHistory`. Direct and reference-backed routes must resolve the same history. Preserve due date, both cut-offs, rule IDs, calendar versions and provenance for downstream valuation.

Generated schedule/event IDs include contract/schedule scope and stable payment-leg identity. Identical inputs retain IDs; distinct contracts remain distinct even on the same payment date.

The [quickstart](quickstart.md) contains the public monthly-fixing-to-payment route and persistence assertions.
