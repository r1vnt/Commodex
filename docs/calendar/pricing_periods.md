# Pricing periods and curve aggregation

The [pricing_periods facade](../../src/commodex/core/calendar/pricing_periods.py) exposes `PricingPeriod`, `PricingPeriodProfile`, `PricingPeriodContext`, resolution, interval arithmetic, decomposition and weighting. It supplies temporal structure for curves; fitting prices remains outside the calendar package.

`resolve_pricing_period` takes a tenor or label plus contractual context. Relative tenors require `reference_timestamp`; `as_of` constrains available information. A profile declares timezone, boundary and monthly-resolution policy. Listed resolution requires eligible contracts, while operational years and seasons need their own definitions. Do not replace an unknown convention with an assumed calendar-month profile.

A period retains nominal start/end and `eligible_intervals`. These may differ when pricing days, clocks or delivery filters exclude part of the nominal span. Use `intersect_periods`, `subtract_periods`, `clip_period` or `compose_strip` to express set operations, then validate the resulting partition.

`decompose_period` and `iter_decompose_period` split into configured components. `calculate_period_weights` requires a method consistent with the contract: elapsed delivery hours, fixing counts or explicit quantities are different denominators. `build_period_aggregation_matrix` and related atomic-grid functions support overlapping curve buckets. Check uncovered atoms and aggregation validation before consuming the matrix.

For balances, use `get_elapsed_period`, `get_remaining_period` and explicit reference timestamps. Empty balances are observable results and should not become an invented next period. The [quickstart](quickstart.md) demonstrates listed `M1` resolution, and [delivery](delivery_periods.md) and [fixings](fixing_schedules.md) explain the downstream schedules. Persist profile/calendar versions and cut-offs with any curve input.
