"""Position limits within a resolution: the holding against supplied levels and exemptions.

Runs only when limit levels are supplied (directly or by a
``PositionLimitProvider``). An account is evaluated on its own unless a
supplied aggregation group contains it: then every account in that group is
read from the ledger and evaluated together under the group id. Holdings in
related contracts (a mini, another maturity) come from ``related_holdings``
for the account and its groups. Groups are inputs; nothing here decides
legal aggregation.
"""

from __future__ import annotations

from ..exceptions import FuturesValidationError
from ..positions.limits import LimitReport, evaluate_limits
from ..results.diagnostics import Severity

__all__ = ["resolve_limits"]


def resolve_limits(state) -> LimitReport | None:
    inputs, holding = state.inputs, state.holding
    if holding is None or not inputs.limit_levels:
        return None
    account = str(inputs.account_id)
    groups = tuple(g for g in inputs.limit_groups if account in {str(a) for a in g.accounts})
    holdings = [holding]
    if groups and inputs.ledger is not None:
        active = {str(x) for x in inputs.ledger.accounts_in(state.instrument.instrument_id)}
        others = sorted(({str(a) for g in groups for a in g.accounts} - {account}) & active)
        holdings += [inputs.ledger.holding(a, state.instrument, state.as_of, known_at=state.known_at)
                     for a in others]
    members = {account, *(str(a) for g in groups for a in g.accounts)}
    holdings += [h for h in inputs.related_holdings
                 if str(h.account_id) in members and h.instrument.instrument_id != state.instrument.instrument_id]
    try:
        report = evaluate_limits(holdings, inputs.limit_levels, on=state.as_of.date(),
                                 exemptions=inputs.limit_exemptions, groups=groups,
                                 rule_versions=inputs.limit_rule_versions, reference_instruments=(state.instrument,))
    except FuturesValidationError as error:
        state.diagnose("limits", "not_evaluated", str(error), Severity.UNRESOLVED)
        return None
    owners = {account, *(str(g.group_id) for g in groups)}
    report = LimitReport(on=report.on, results=tuple(r for r in report.results if r.owner in owners))
    for result in report.breaches:
        state.diagnose("limits", "breach", f"{result.rule_id} v{result.rule_version} ({result.scope.value}) "
                       f"breached: position {result.position}, limit {result.limit}", Severity.WARNING)
    for result in report.accountability:
        state.diagnose("limits", "accountability", f"{result.rule_id} v{result.rule_version} above its "
                       f"accountability level {result.accountability_level}")
    return report
