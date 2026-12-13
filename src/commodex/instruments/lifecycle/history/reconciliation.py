"""Historical balances use the obligation engine's own discharge and waiver rules."""

from dataclasses import replace

from ..obligations.types import ObligationState, ObligationStatus
from .point_in_time import PointInTime, reached
from .revisions import schedule_versions


def obligation_balances(history, effective_at, *, known_at=None):
    point = PointInTime(effective_at, known_at)
    versions = schedule_versions(history, point)
    terms = {item.obligation.obligation_id: item.obligation
             for item in versions[-1].obligations} if versions else {}
    latest = next((entry.value for entry in reversed(history.entries)
                   if isinstance(entry.value, ObligationState)
                   and reached(entry.known_at, point.known_at)), None)
    balances = []
    if latest is not None:
        for link in latest:
            if not point.visible(link.origin):
                continue
            actions = []
            for action in link.actions:
                if not point.visible(action.event):
                    break
                actions.append(action)
            # Revised terms only apply to obligations backed by actual origin evidence.
            obligation = terms.get(link.obligation_id, link.obligation)
            if type(obligation) is not type(link.obligation) or (
                getattr(obligation, "contract_id", None) != getattr(link.obligation, "contract_id", None)
            ):
                raise ValueError("Schedule and historical obligation identities disagree")
            balances.append(replace(link, obligation=obligation,
                                    due_date=getattr(obligation, "due_date", link.due_date),
                                    actions=tuple(actions), as_of=point.effective_at))
    return tuple(balances)


def reconcile_state(state, balances):
    if not balances:
        return state
    remaining = {b.obligation_id for b in balances if not b.status.resolved}
    other = state.outstanding_obligation_ids.difference(b.obligation_id for b in balances)
    ids = other.union(remaining)
    progress = "discharged"
    if ids:
        contingent = not other and all(b.status == ObligationStatus.CONTINGENT for b in balances
                                      if not b.status.resolved)
        progress = "contingent" if contingent else "outstanding"
    return replace(state, obligation=progress, outstanding_obligation_ids=ids)
