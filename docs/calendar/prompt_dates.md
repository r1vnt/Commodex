# Prompt notation and eligible prompt dates

Commodex has two related surfaces. The [prompts package](../../src/commodex/core/calendar/prompts/__init__.py) parses/formats notation and resolves abbreviated years. The [contract_cycles facade](../../src/commodex/core/calendar/contract_cycles.py) exposes listing-aware and LME-style prompt-date generation. Keep these responsibilities distinct.

`parse_prompt_code` interprets a label under a notation profile and year-resolution context. `resolve_prompt_code` adds resolution context. An abbreviated year needs a declared policy/reference; selecting the nearest plausible year without context can create the wrong contract. Retain the resolved tenor and explanation rather than only the original label.

For configured LME-style structures, `resolve_cash_prompt`, `resolve_tom_prompt`, `resolve_three_month_prompt` and `generate_lme_prompt_curve` use explicit calendars and `LMEPromptConfig`. Daily, weekly and monthly prompt horizons need their own eligibility rules. A third Wednesday can still be invalid under a specific contract's restrictions.

`PromptOverrideNotice`, `resolve_prompt_override`, `get_eligible_prompt_dates` and `is_valid_lme_prompt` expose substitution/eligibility logic. Published substitutions require exact scope and availability metadata; they must not silently become generic holiday adjustments or alter unrelated products.

For relative exchange contracts such as `M1`, prefer `resolve_pricing_period` with the eligible chain as shown in the [quickstart](quickstart.md). Notation profiles and bundled prompt defaults are research/configuration tools. Verified current listing horizons, holiday exceptions and substitutions require the applicable product evidence.
