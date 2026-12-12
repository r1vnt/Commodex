# Trading sessions and date attribution

The [sessions API](../../src/commodex/core/calendar/sessions.py) models `SessionSchedule`, `SessionOverride` and `SessionCalendar`. A calendar supplies timezone, eligibility calendar, effective schedules and dated overrides. Timezone ambiguity and nonexistent-time policies are explicit; session-calendar defaults are strict.

`get_session(calendar, trade_date, as_of=...)` resolves one labelled trading date. `get_sessions` resolves a bounded range. `get_session_intervals(..., permission=...)` selects intervals for execution, order entry or cancellation. An interval where cancellation is permitted is not necessarily an executable trading window.

Use `trade_date_for_timestamp` or `session_for_timestamp` to attribute an instant. An overnight session's trading date can differ from both its local opening date and its UTC date. `session_duration` and `trading_duration` measure eligible elapsed intervals, including breaks and timezone transitions; do not infer duration by subtracting local clock readings.

For upcoming activity, `next_session`, `next_open` and `next_close` accept bounded searches. `is_trading_allowed` and the order-entry/cancellation queries answer different operational questions. Select the relevant permission when calculating deadlines.

Session amendments may change only closing time, cancel a date or replace another declared field. The [notice adapter](adapters.md) retains source/review evidence, and shared reference resolution handles explicit precedence. Venue templates, imported backend schedules and generic sessions still require product-specific verification. The [exchange session templates](../../src/commodex/core/calendar/exchanges/session_templates.py) and delivery-relative rules configure these engines without establishing universal exchange hours.
