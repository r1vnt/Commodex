"""Declarative structural capability catalogue and query services (Section 7).

Capabilities declare which operations and contractual behaviours an instrument
structurally supports—preventing deep inheritance hierarchies while keeping
structural support strictly distinct from live lifecycle permissibility.
For example, an American option has ``InstrumentCapability.EXERCISABLE`` even
when its current lifecycle state does not permit exercise.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Literal

from .base import BaseInstrument, CompositeInstrument
from .classification import (
    _PATH_DEPENDENT_PAYOFF_HINTS,
    _QUANTITY_OPTIONALITY_TYPES,
    _detect_quantity_optionality_from_instrument,
)
from .enums import InstrumentCapability, InstrumentType, LegRole, ValidationSeverity
from .exceptions import UnsupportedInstrumentCapabilityError
from .types import (
    InstrumentCapabilities,
    InstrumentValidationIssue,
    InstrumentValidationResult,
)

__all__ = (
    "InstrumentCapability",
    "InstrumentCapabilities",
    "CAPABILITY_CATALOGUE",
    "CAPABILITY_DESCRIPTIONS",
    "get_capabilities",
    "has_capability",
    "has_all_capabilities",
    "has_any_capability",
    "require_capability",
    "validate_capabilities",
    "derive_capabilities",
    "combine_capabilities",
)

# Section 7.1 — The 27 structural capabilities in the standard catalogue
CAPABILITY_CATALOGUE: frozenset[InstrumentCapability] = frozenset(
    {
        InstrumentCapability.HAS_UNDERLYING,
        InstrumentCapability.HAS_EXPIRY,
        InstrumentCapability.HAS_MATURITY,
        InstrumentCapability.HAS_DELIVERY_PERIOD,
        InstrumentCapability.HAS_FIXED_QUANTITY,
        InstrumentCapability.HAS_VARIABLE_QUANTITY,
        InstrumentCapability.HAS_MULTIPLE_LEGS,
        InstrumentCapability.HAS_PREMIUM,
        InstrumentCapability.HAS_STRIKE,
        InstrumentCapability.HAS_FIXINGS,
        InstrumentCapability.HAS_CASHFLOWS,
        InstrumentCapability.HAS_PHYSICAL_OBLIGATIONS,
        InstrumentCapability.CASH_SETTLEABLE,
        InstrumentCapability.PHYSICALLY_SETTLEABLE,
        InstrumentCapability.EXERCISABLE,
        InstrumentCapability.ASSIGNABLE,
        InstrumentCapability.PARTIALLY_EXERCISABLE,
        InstrumentCapability.PATH_DEPENDENT,
        InstrumentCapability.PROVISIONALLY_PRICED,
        InstrumentCapability.AMENDABLE,
        InstrumentCapability.CALLABLE,
        InstrumentCapability.EXTENDIBLE,
        InstrumentCapability.TRANSFERABLE,
        InstrumentCapability.NETTABLE,
        InstrumentCapability.ROLLABLE,
        InstrumentCapability.REBALANCEABLE,
        InstrumentCapability.MARGINED,
    }
)

CAPABILITY_DESCRIPTIONS: Mapping[InstrumentCapability, str] = MappingProxyType(
    {
        InstrumentCapability.HAS_UNDERLYING: "References an economic underlying",
        InstrumentCapability.HAS_EXPIRY: "Defined expiration event",
        InstrumentCapability.HAS_MATURITY: "Defined contractual maturity",
        InstrumentCapability.HAS_DELIVERY_PERIOD: "Applicable delivery exposure",
        InstrumentCapability.HAS_FIXED_QUANTITY: "Fixed contractual quantity",
        InstrumentCapability.HAS_VARIABLE_QUANTITY: "Quantity depends on supplied inputs",
        InstrumentCapability.HAS_MULTIPLE_LEGS: "Contains several economic components",
        InstrumentCapability.HAS_PREMIUM: "Applicable premium obligation",
        InstrumentCapability.HAS_STRIKE: "Applicable exercise strike",
        InstrumentCapability.HAS_FIXINGS: "Requires contractual observations",
        InstrumentCapability.HAS_CASHFLOWS: "Generates monetary obligations",
        InstrumentCapability.HAS_PHYSICAL_OBLIGATIONS: "Requires physical performance",
        InstrumentCapability.CASH_SETTLEABLE: "Supports cash settlement",
        InstrumentCapability.PHYSICALLY_SETTLEABLE: "Supports physical settlement",
        InstrumentCapability.EXERCISABLE: "Contains exercise rights",
        InstrumentCapability.ASSIGNABLE: "Supports contractual assignment",
        InstrumentCapability.PARTIALLY_EXERCISABLE: "Permits partial exercise",
        InstrumentCapability.PATH_DEPENDENT: "Depends on historical observation path",
        InstrumentCapability.PROVISIONALLY_PRICED: "Supports provisional pricing",
        InstrumentCapability.AMENDABLE: "Supports applicable contractual amendment",
        InstrumentCapability.CALLABLE: "Contains cancellation or redemption rights",
        InstrumentCapability.EXTENDIBLE: "Contains extension rights",
        InstrumentCapability.TRANSFERABLE: "Transferable subject to applicable terms",
        InstrumentCapability.NETTABLE: "Potentially eligible for contractual netting",
        InstrumentCapability.ROLLABLE: "Supports defined rolling arrangements",
        InstrumentCapability.REBALANCEABLE: "Supports constituent rebalancing",
        InstrumentCapability.MARGINED: "Applicable variation or margin arrangements",
    }
)

_CASH_METHODS: frozenset[str] = frozenset({"cash", "net_cash", "gross_cash", "hybrid", "optional"})
_PHYSICAL_METHODS: frozenset[str] = frozenset(
    {"physical", "net_physical", "gross_physical", "in_kind", "hybrid", "optional"}
)
_CASH_ONLY_METHODS: frozenset[str] = frozenset({"cash", "net_cash", "gross_cash"})
_PHYSICAL_ONLY_METHODS: frozenset[str] = frozenset({"physical", "net_physical", "gross_physical", "in_kind"})


CapabilitySource = BaseInstrument | InstrumentCapabilities | Iterable[InstrumentCapability | str]


def _coerce_cap(capability: InstrumentCapability | str) -> InstrumentCapability:
    if isinstance(capability, InstrumentCapability):
        return capability
    return InstrumentCapability(str(capability).strip().lower())


def _extract_capabilities(
    target: CapabilitySource,
    *,
    include_derived: bool = True,
) -> InstrumentCapabilities:
    if isinstance(target, InstrumentCapabilities):
        return target
    if isinstance(target, BaseInstrument):
        if include_derived:
            return derive_capabilities(target)
        return InstrumentCapabilities(target.get_capabilities())
    if isinstance(target, (str, bytes)):
        raise TypeError("Expected BaseInstrument, InstrumentCapabilities, or iterable of capabilities")
    return InstrumentCapabilities(frozenset(_coerce_cap(c) for c in target))


# ---------------------------------------------------------------------------
# Section 7.2 — Required public capability functions
# ---------------------------------------------------------------------------


def derive_capabilities(instrument: BaseInstrument) -> InstrumentCapabilities:
    """Derive structural capabilities from an instrument's explicit definition.

    Indicates structural support only—never live lifecycle permissibility.
    """
    if not isinstance(instrument, BaseInstrument):
        raise TypeError("instrument must be a BaseInstrument instance")

    caps: set[InstrumentCapability] = set(instrument.get_capabilities())
    it = instrument.get_instrument_type()
    terms = instrument.get_terms()
    params = terms.parameters
    underlyings = instrument.get_underlyings()
    qd = instrument.get_quantity_definition()
    sd = instrument.get_settlement_definition()
    obs = instrument.get_required_observations()
    payoffs = instrument.get_payoff_requirements()
    cashflows = instrument.get_cashflow_requirements()

    # Underlying
    if underlyings:
        caps.add(InstrumentCapability.HAS_UNDERLYING)

    # Expiry / Maturity
    if terms.maturity_date is not None:
        caps.add(InstrumentCapability.HAS_MATURITY)
    if it in {InstrumentType.FUTURE, InstrumentType.OPTION} or params.get("expiry_date") is not None or params.get("has_expiry") is True:
        caps.add(InstrumentCapability.HAS_EXPIRY)

    # Delivery period / physical obligations
    if (
        params.get("delivery_period") is not None
        or params.get("has_delivery_period") is True
        or it in {InstrumentType.PHYSICAL, InstrumentType.STORAGE, InstrumentType.CAPACITY, InstrumentType.TRANSPORTATION}
        or (sd is not None and sd.delivery_mechanism is not None)
    ):
        caps.add(InstrumentCapability.HAS_DELIVERY_PERIOD)

    # Quantity fixed vs variable
    has_qty_opt = _detect_quantity_optionality_from_instrument(instrument)
    if has_qty_opt or params.get("quantity_type") in {"variable", "profiled", "rate_based", "formula_based"}:
        caps.add(InstrumentCapability.HAS_VARIABLE_QUANTITY)
    elif qd is not None:
        if qd.basis and any(k in qd.basis.lower() for k in ("variable", "swing", "formula", "profile")):
            caps.add(InstrumentCapability.HAS_VARIABLE_QUANTITY)
        elif qd.quantity is not None:
            caps.add(InstrumentCapability.HAS_FIXED_QUANTITY)

    # Multiple legs / composite
    if (
        isinstance(instrument, CompositeInstrument)
        or InstrumentCapability.MULTI_LEG in caps
        or InstrumentCapability.COMPOSITE in caps
        or len(terms.legs) > 1
        or it in {InstrumentType.SWAP, InstrumentType.SPREAD, InstrumentType.BASKET}
    ):
        caps.add(InstrumentCapability.HAS_MULTIPLE_LEGS)

    # Premium & Strike
    if (
        it is InstrumentType.OPTION
        or params.get("premium") is not None
        or any(leg.role == LegRole.PREMIUM.value for leg in terms.legs)
        or any("premium" in cf.cashflow_id.lower() for cf in cashflows)
    ):
        caps.add(InstrumentCapability.HAS_PREMIUM)
    if (
        params.get("strike") is not None
        or params.get("strike_price") is not None
        or any("strike" in p.parameters or "strike_price" in p.parameters for p in payoffs)
        or any("strike" in inp.lower() for p in payoffs for inp in p.required_inputs)
    ):
        caps.add(InstrumentCapability.HAS_STRIKE)

    # Fixings / observations
    if obs:
        caps.add(InstrumentCapability.HAS_FIXINGS)
        caps.add(InstrumentCapability.OBSERVABLE)

    # Cashflows & monetary settlement
    if cashflows or any(ob.obligation_type == "cash" for ob in terms.obligations):
        caps.add(InstrumentCapability.HAS_CASHFLOWS)
        caps.add(InstrumentCapability.CASHFLOW_GENERATING)

    # Physical obligations & settlement methods
    if sd is not None:
        m = sd.settlement_method
        if m in _CASH_METHODS:
            caps.add(InstrumentCapability.CASH_SETTLEABLE)
            caps.add(InstrumentCapability.HAS_CASHFLOWS)
        if m in _PHYSICAL_METHODS or sd.delivery_mechanism is not None:
            caps.add(InstrumentCapability.PHYSICALLY_SETTLEABLE)
            caps.add(InstrumentCapability.HAS_PHYSICAL_OBLIGATIONS)
    if any(ob.obligation_type in {"physical", "physical_delivery", "entitlement"} for ob in terms.obligations):
        caps.add(InstrumentCapability.HAS_PHYSICAL_OBLIGATIONS)
    if InstrumentCapability.PHYSICAL in caps or InstrumentCapability.DELIVERABLE in caps:
        caps.add(InstrumentCapability.HAS_PHYSICAL_OBLIGATIONS)
        caps.add(InstrumentCapability.PHYSICALLY_SETTLEABLE)

    # Exercise, assignment, partial exercise, callable, extendible
    if it is InstrumentType.OPTION:
        caps.add(InstrumentCapability.EXERCISABLE)
        caps.add(InstrumentCapability.ASSIGNABLE)
    for opt in terms.optionalities:
        ot = opt.optionality_type
        if opt.exercise_style is not None or "exercise" in ot or ot in _QUANTITY_OPTIONALITY_TYPES:
            caps.add(InstrumentCapability.EXERCISABLE)
        if opt.parameters.get("partial_exercise") is True or "partial" in ot:
            caps.add(InstrumentCapability.EXERCISABLE)
            caps.add(InstrumentCapability.PARTIALLY_EXERCISABLE)
        if opt.parameters.get("assignable") is True or "assign" in ot:
            caps.add(InstrumentCapability.ASSIGNABLE)
        if "call" in ot or "cancel" in ot or "redemption" in ot or "termination" in ot:
            caps.add(InstrumentCapability.CALLABLE)
        if "extend" in ot or "extension" in ot or "renewal" in ot or "roll" in ot:
            caps.add(InstrumentCapability.EXTENDIBLE)

    # Path dependence
    if (
        params.get("path_dependent") is True
        or any(
            any(h in p.payoff_type for h in _PATH_DEPENDENT_PAYOFF_HINTS)
            or p.parameters.get("path_dependent") is True
            for p in payoffs
        )
    ):
        caps.add(InstrumentCapability.PATH_DEPENDENT)

    # Provisional pricing, amendable, transferable, nettable, rollable, rebalanceable, margined
    if params.get("provisional_pricing") is True or params.get("provisionally_priced") is True:
        caps.add(InstrumentCapability.PROVISIONALLY_PRICED)
    if params.get("amendable") is True:
        caps.add(InstrumentCapability.AMENDABLE)
    if params.get("transferable") is True or it is InstrumentType.ENTITLEMENT or InstrumentCapability.ENTITLEMENT in caps:
        caps.add(InstrumentCapability.TRANSFERABLE)
    if params.get("nettable") is True or (sd is not None and sd.settlement_method in {"net_cash", "net_physical"}):
        caps.add(InstrumentCapability.NETTABLE)
    if params.get("rollable") is True or it is InstrumentType.FUTURE:
        caps.add(InstrumentCapability.ROLLABLE)
    if params.get("rebalanceable") is True or it is InstrumentType.BASKET:
        caps.add(InstrumentCapability.REBALANCEABLE)
    if params.get("margined") is True or it is InstrumentType.FUTURE:
        caps.add(InstrumentCapability.MARGINED)

    # Composite instruments inherit structural capabilities from components
    if isinstance(instrument, CompositeInstrument):
        for comp in instrument.components:
            caps.update(derive_capabilities(comp).capabilities)
        caps.add(InstrumentCapability.HAS_MULTIPLE_LEGS)
        caps.add(InstrumentCapability.COMPOSITE)

    return InstrumentCapabilities(frozenset(caps))


def get_capabilities(
    target: CapabilitySource,
    *,
    include_derived: bool = True,
) -> InstrumentCapabilities:
    """Return the immutable :class:`InstrumentCapabilities` for an instrument or capability set."""
    return _extract_capabilities(target, include_derived=include_derived)


def has_capability(
    target: CapabilitySource,
    capability: InstrumentCapability | str,
    *,
    include_derived: bool = True,
) -> bool:
    """Return True if ``target`` structurally supports ``capability``."""
    return _extract_capabilities(target, include_derived=include_derived).has(_coerce_cap(capability))


def has_all_capabilities(
    target: CapabilitySource,
    required: Iterable[InstrumentCapability | str],
    *,
    include_derived: bool = True,
) -> bool:
    """Return True if ``target`` structurally supports every capability in ``required``."""
    caps = _extract_capabilities(target, include_derived=include_derived)
    return caps.supports_all(required)


def has_any_capability(
    target: CapabilitySource,
    candidates: Iterable[InstrumentCapability | str],
    *,
    include_derived: bool = True,
) -> bool:
    """Return True if ``target`` structurally supports at least one capability in ``candidates``."""
    caps = _extract_capabilities(target, include_derived=include_derived)
    return caps.supports_any(candidates)


def require_capability(
    target: CapabilitySource,
    capability: InstrumentCapability | str,
    *,
    message: str | None = None,
    include_derived: bool = True,
) -> None:
    """Assert that ``target`` supports ``capability``, raising ``ValueError`` otherwise."""
    cap = _coerce_cap(capability)
    if not has_capability(target, cap, include_derived=include_derived):
        if message:
            raise UnsupportedInstrumentCapabilityError(message)
        label = (
            f"Instrument {target.instrument_id!r}"
            if isinstance(target, BaseInstrument)
            else "Target capability set"
        )
        raise UnsupportedInstrumentCapabilityError(
            f"{label} does not support required capability {cap.value!r}",
            instrument_id=getattr(target, "instrument_id", None), expected=cap.value, field_path="capabilities",
        )


def combine_capabilities(
    *sources: CapabilitySource,
    mode: Literal["union", "intersection"] = "union",
    include_derived: bool = True,
) -> InstrumentCapabilities:
    """Combine multiple capability sources using set ``union`` or ``intersection``."""
    if mode not in ("union", "intersection"):
        raise ValueError(f"Unsupported combine mode {mode!r}; expected 'union' or 'intersection'")
    if not sources:
        return InstrumentCapabilities()
    sets = [_extract_capabilities(src, include_derived=include_derived).capabilities for src in sources]
    if mode == "union":
        merged: set[InstrumentCapability] = set()
        for s in sets:
            merged.update(s)
        return InstrumentCapabilities(frozenset(merged))
    common = set(sets[0])
    for s in sets[1:]:
        common.intersection_update(s)
    return InstrumentCapabilities(frozenset(common))


def validate_capabilities(
    capabilities: CapabilitySource,
    *,
    instrument: BaseInstrument | None = None,
) -> InstrumentValidationResult:
    """Validate internal structural coherence of a capability set and consistency with ``instrument``."""
    caps = _extract_capabilities(capabilities, include_derived=False)
    cap_set = caps.capabilities
    issues: list[InstrumentValidationIssue] = []
    iid = instrument.instrument_id if instrument is not None else None

    if InstrumentCapability.PARTIALLY_EXERCISABLE in cap_set and InstrumentCapability.EXERCISABLE not in cap_set:
        issues.append(
            InstrumentValidationIssue(
                code="CAP_PARTIAL_WITHOUT_EXERCISABLE",
                severity=ValidationSeverity.ERROR,
                message="PARTIALLY_EXERCISABLE requires EXERCISABLE capability",
                field_path="capabilities",
                instrument_id=iid,
            )
        )

    is_multi = (
        InstrumentCapability.HAS_MULTIPLE_LEGS in cap_set
        or InstrumentCapability.MULTI_LEG in cap_set
        or InstrumentCapability.COMPOSITE in cap_set
    )

    if InstrumentCapability.SINGLE_LEG in cap_set and is_multi:
        issues.append(
            InstrumentValidationIssue(
                code="CAP_SINGLE_AND_MULTI_LEG",
                severity=ValidationSeverity.ERROR,
                message="Cannot declare SINGLE_LEG alongside MULTI_LEG, HAS_MULTIPLE_LEGS, or COMPOSITE",
                field_path="capabilities",
                instrument_id=iid,
            )
        )

    if (
        InstrumentCapability.HAS_FIXED_QUANTITY in cap_set
        and InstrumentCapability.HAS_VARIABLE_QUANTITY in cap_set
        and not is_multi
    ):
        issues.append(
            InstrumentValidationIssue(
                code="CAP_FIXED_AND_VARIABLE_QUANTITY",
                severity=ValidationSeverity.ERROR,
                message="Single-leg instrument cannot simultaneously declare HAS_FIXED_QUANTITY and HAS_VARIABLE_QUANTITY",
                field_path="capabilities",
                instrument_id=iid,
            )
        )

    if (
        InstrumentCapability.LINEAR in cap_set
        and InstrumentCapability.NON_LINEAR in cap_set
        and InstrumentCapability.COMPOSITE not in cap_set
    ):
        issues.append(
            InstrumentValidationIssue(
                code="CAP_LINEAR_AND_NON_LINEAR",
                severity=ValidationSeverity.ERROR,
                message="Non-composite instrument cannot simultaneously declare LINEAR and NON_LINEAR",
                field_path="capabilities",
                instrument_id=iid,
            )
        )

    if instrument is not None:
        if InstrumentCapability.HAS_UNDERLYING in cap_set and not instrument.get_underlyings():
            issues.append(
                InstrumentValidationIssue(
                    code="CAP_UNDERLYING_MISSING",
                    severity=ValidationSeverity.ERROR,
                    message="HAS_UNDERLYING declared but instrument defines no underlying_references",
                    field_path="underlying_references",
                    instrument_id=iid,
                )
            )
        sd = instrument.get_settlement_definition()
        if sd is not None:
            if (
                InstrumentCapability.PHYSICALLY_SETTLEABLE in cap_set
                and sd.settlement_method in _CASH_ONLY_METHODS
                and sd.delivery_mechanism is None
            ):
                issues.append(
                    InstrumentValidationIssue(
                        code="CAP_PHYSICAL_ON_CASH_ONLY",
                        severity=ValidationSeverity.ERROR,
                        message="PHYSICALLY_SETTLEABLE conflicts with cash-only settlement_definition",
                        field_path="terms.settlement_definition",
                        instrument_id=iid,
                    )
                )
            if (
                InstrumentCapability.CASH_SETTLEABLE in cap_set
                and sd.settlement_method in _PHYSICAL_ONLY_METHODS
            ):
                issues.append(
                    InstrumentValidationIssue(
                        code="CAP_CASH_ON_PHYSICAL_ONLY",
                        severity=ValidationSeverity.ERROR,
                        message="CASH_SETTLEABLE conflicts with physical-only settlement_definition",
                        field_path="terms.settlement_definition",
                        instrument_id=iid,
                    )
                )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(
        is_valid=not has_errors,
        issues=tuple(issues),
        instrument_id=iid,
    )
