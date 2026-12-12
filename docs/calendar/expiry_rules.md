# Expiry and lifecycle rules

Use [expiry_rules](../../src/commodex/core/calendar/expiry_rules.py) for rule registration, lookup, evaluation and tracing. `ExpiryRuleRegistry` stores rules, lifecycle definitions, contracts and overrides. `get_expiry_rule` takes applicability and optional public/recorded cut-offs; `evaluate_expiry_rule` evaluates an explicit rule against a contract.

`contract_dates.get_contract_lifecycle` is the public route for related contract events. A `ContractDateRule` declares event type, anchor, calculation, cutoff, version, applicability, dependencies and source metadata. A `LifecycleDefinition` declares which rules belong to the product. The dependency graph checks missing and circular dependencies rather than assuming an evaluation order.

| Distinction | Consequence |
| --- | --- |
| Expiry versus last trade | They need not share a date or clock |
| Notice versus delivery | Physical delivery risks require their own events |
| Date-only versus timestamp | A known date does not justify an invented market cutoff |
| Calendar versus business-day offset | A holiday basis is required for the latter |
| Rule applicability versus information time | A later amendment cannot be used before it was available |

Use `explain_expiry_rule`, `trace_expiry_calculation` and lifecycle provenance to inspect how the date was obtained. Strict lifecycle evaluation requires suitable source evidence; synthetic examples explicitly use research settings. The [quickstart](quickstart.md) demonstrates registration/evaluation, while the [support manifest](../../src/commodex/core/calendar/reference_data/manifests/coverage.json) limits source-checked Brent cases to their literal months and activities. Generic product templates do not certify a full exchange calendar.
