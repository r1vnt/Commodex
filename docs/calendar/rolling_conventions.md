# Roll decisions, weights and exposure transfer

The public facade is [roll_schedules](../../src/commodex/core/calendar/roll_schedules.py). A roll schedule is an auditable exposure-transfer plan. It does not execute trades or determine a futures contract's legal expiry.

`RollStrategySpec` declares selection, triggers, windows, weights and constraints. `generate_roll_schedule(outgoing_contract, contract_universe, strategy, as_of=..., ...)` requires an explicit decision-date basis through `timezone` or a trade-date resolver. Strategy publication/ingestion metadata and effective dates are checked before use.

Eligibility can depend on maturity, notice/delivery proximity, trading availability and liquidity. Unknown eligibility is different from verified eligibility. Tie breaks and unavailable-trigger fallbacks must be declared. Observed volume/open interest must have been available at the decision time; final revised data cannot silently leak into a historical crossover test.

`generate_roll_weights` supplies declared transfer profiles. Constant-maturity helpers compute bracketing contracts and weights under an explicit maturity basis. Multi-contract and multi-leg helpers validate transfer matrices, residual allocations and exposure conservation. A mathematical weight profile does not establish that the required contracts/windows were executable.

Preserve schedule revisions and execution observations separately. `get_roll_state`, `revise_roll_schedule`, `list_roll_revisions` and historical reconstruction expose different aspects of that lifecycle. Actual fills belong in the execution records, not inferred from elapsed scheduled steps.

For curves, store the strategy version, contract universe, decision cut-off, observation sources, constraints and resulting transfer weights. Keep [contract expiry](expiry_rules.md), physical delivery and [settlement](settlement_calendars.md) as independent contractual inputs. Bundled strategies and synthetic observation providers do not certify an official exchange/index methodology.
