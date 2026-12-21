"""Allowlisted audit rendering. No raw context, exception text or provider payloads."""
from decimal import Decimal
from .component_breakdown import component_breakdown
from .missing_requirements import missing_requirements
from .numerical_diagnostics import numerical_diagnostics
from .trace import trace_steps
from .types import AuditReport
from .validation import validate_report
from .warnings import warning_codes


def build_audit_report(outcome, *, payoff=None):
    result = getattr(outcome, "result", outcome)
    ref = result.payoff_reference
    core = getattr(outcome, "core_result", None)
    lines = component_breakdown(result)
    value = getattr(core, "value", None)
    if len(lines) == 1 and result.is_complete and core is None:
        value = lines[0].amount
    def term(name):
        amount = getattr(payoff, name, None)
        return amount if isinstance(amount, Decimal) else None

    return validate_report(AuditReport(
        payoff_id=ref.payoff_id, version=ref.version, mode=result.evaluation_mode.value,
        status=result.evaluation_status.value, components=lines, outstanding=missing_requirements(result),
        steps=trace_steps(outcome), calculations=tuple(dict.fromkeys(numerical_diagnostics(result))),
        warnings=warning_codes(result), context_fingerprint=result.context_fingerprint,
        contractual_quantity=term("quantity"), strike=term("strike_price"),
        analytical_amount=value if result.is_complete else None, currency=ref.currency,
    ))


def render_audit_report(report):
    rows = [f"Payoff {report.payoff_id} (version {report.version or 'unspecified'})",
            f"Mode {report.mode}, status {report.status}"]
    if report.contractual_quantity is not None:
        rows.append(f"Contractual quantity {report.contractual_quantity}")
    if report.strike is not None:
        rows.append(f"Strike {report.strike}")
    rows.extend(f"{key.replace('_', ' ').capitalize()} {value}" for key, value in report.calculations)
    if report.realised_fraction is not None:
        rows.append(f"Realised observation weight {report.realised_fraction:.4%}")
    for line in report.components:
        measure = f"{line.currency} {line.amount}" if line.amount is not None else f"{line.quantity} {line.unit}"
        rows.append(f"{line.leg_id} ({line.category}) {measure}")
    if report.outstanding:
        rows.append(f"{len(report.outstanding)} mandatory inputs outstanding")
    if report.status != "complete":
        rows.append("Final settlement payoff is not yet determinable")
    elif report.analytical_amount is not None:
        rows.append(f"Analytical amount {report.currency or ''} {report.analytical_amount}")
    return "\n".join(rows)
