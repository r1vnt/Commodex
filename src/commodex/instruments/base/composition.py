"""Composable instrument and leg assembly for Commodex (Section 25).

Enables arbitrary commodity instruments and legs to be assembled from reusable
economic components across all 10 composition structures (additive, signed,
ratio-based, weighted, conditional, nested, multi-currency, multi-period,
physical-financial, and contingent) while strictly preserving individual leg
identities, directions, lifecycle references, quantities/units, currencies,
payoff/settlement references, and legal contractual boundaries.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from typing import Any

from ..lifecycle.types import LifecycleReference
from ..specifications.identifiers import InstrumentId, _text
from ..specifications.types import SpecificationReference
from .base import BaseInstrument, CompositeInstrument
from .dependencies import detect_dependency_cycles, get_transitive_dependencies
from .enums import InstrumentCapability, InstrumentType, LegRole, ValidationSeverity
from .legs import compose_legs as _compose_leg_group
from .types import (
    InstrumentDependency,
    InstrumentLeg,
    InstrumentTerms,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    InstrumentVersion,
    LegId,
    _coerce_ratio,
    _encode_value,
)
from .underlying import _classify_unit_dimension

__all__ = (
    # Section 25.1 — Composition Structures & Flattened Views
    "CompositionStructure",
    "FlattenedComponent",
    "FlattenedComposition",
    # Section 25.2 — All 11 required public functions
    "compose_instruments",
    "compose_legs",
    "validate_composition",
    "flatten_composition",
    "get_leaf_instruments",
    "scale_composition",
    "reverse_composition",
    "get_composition_dependencies",
    "detect_composition_cycles",
    "get_composition_capabilities",
    "normalise_composition",
)


# ---------------------------------------------------------------------------
# Section 25.1 — Composition Structures (10 Structures)
# ---------------------------------------------------------------------------


class CompositionStructure(StrEnum):
    """All 10 supported economic instrument composition structures (Section 25.1)."""

    ADDITIVE = "additive"
    SIGNED = "signed"
    RATIO_BASED = "ratio_based"
    WEIGHTED = "weighted"
    CONDITIONAL = "conditional"
    NESTED = "nested"
    MULTI_CURRENCY = "multi_currency"
    MULTI_PERIOD = "multi_period"
    PHYSICAL_FINANCIAL = "physical_financial"
    CONTINGENT = "contingent"


_STRUCTURE_DEFAULT_INSTRUMENT_TYPE: dict[CompositionStructure, InstrumentType] = {
    CompositionStructure.ADDITIVE: InstrumentType.BASKET,
    CompositionStructure.SIGNED: InstrumentType.SPREAD,
    CompositionStructure.RATIO_BASED: InstrumentType.SPREAD,
    CompositionStructure.WEIGHTED: InstrumentType.BASKET,
    CompositionStructure.CONDITIONAL: InstrumentType.STRUCTURED,
    CompositionStructure.NESTED: InstrumentType.STRUCTURED,
    CompositionStructure.MULTI_CURRENCY: InstrumentType.STRUCTURED,
    CompositionStructure.MULTI_PERIOD: InstrumentType.STRUCTURED,
    CompositionStructure.PHYSICAL_FINANCIAL: InstrumentType.HYBRID,
    CompositionStructure.CONTINGENT: InstrumentType.STRUCTURED,
}


def _coerce_structure(raw: CompositionStructure | str) -> CompositionStructure:
    if isinstance(raw, CompositionStructure):
        return raw
    key = _text(str(raw), "structure").lower()
    if key == "bundle":
        return CompositionStructure.ADDITIVE
    return CompositionStructure(key)


def _mul_exact(a: Decimal | Fraction, b: Decimal | Fraction) -> Decimal | Fraction:
    if isinstance(a, Fraction) and isinstance(b, Fraction):
        return a * b
    if isinstance(a, Fraction):
        return a * Fraction(b)
    if isinstance(b, Fraction):
        return Fraction(a) * b
    return a * b


def _div_exact(a: Decimal | Fraction, b: Decimal | Fraction) -> Decimal | Fraction:
    if b == 0:
        raise ZeroDivisionError("Cannot divide composition weight by zero")
    if isinstance(a, Fraction) or isinstance(b, Fraction):
        return Fraction(a) / Fraction(b)
    # Keep exact Decimal if division terminates cleanly, otherwise use exact Fraction
    frac = Fraction(a) / Fraction(b)
    denom = frac.denominator
    d = denom
    while d % 2 == 0:
        d //= 2
    while d % 5 == 0:
        d //= 5
    if d == 1:
        return a / b
    return frac


def _component_unit(inst: BaseInstrument) -> str | None:
    if inst.terms.quantity is not None:
        u = getattr(inst.terms.quantity, "unit", None)
        if u:
            return str(u)
    if inst.terms.quantity_definition is not None and inst.terms.quantity_definition.unit:
        return inst.terms.quantity_definition.unit
    if inst.underlying_references and inst.underlying_references[0].unit:
        return inst.underlying_references[0].unit
    return None


def _component_currency(inst: BaseInstrument) -> str | None:
    if inst.terms.settlement_definition is not None and inst.terms.settlement_definition.settlement_currency:
        return inst.terms.settlement_definition.settlement_currency
    return inst.terms.currency


@dataclass(frozen=True, slots=True, kw_only=True)
class FlattenedComponent:
    """Analytical leaf view inside a flattened composition (retains lineage & contractual references)."""

    component: BaseInstrument
    effective_weight: Decimal | Fraction
    path: tuple[str, ...]
    direction: str
    lifecycle_reference: LifecycleReference | None = None
    currency: str | None = None
    unit: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "instrument_id": str(self.component.instrument_id),
            "effective_weight": _encode_value(self.effective_weight),
            "path": list(self.path),
            "direction": self.direction,
            "lifecycle_id": str(self.lifecycle_reference.lifecycle_id) if self.lifecycle_reference is not None else None,
            "currency": self.currency,
            "unit": self.unit,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class FlattenedComposition:
    """Analytical flattened exposure view preserving the untouched original composite agreement."""

    original_composite: BaseInstrument
    leaves: tuple[FlattenedComponent, ...]
    structure: CompositionStructure
    preserves_contractual_boundaries: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_instrument_id": str(self.original_composite.instrument_id),
            "structure": self.structure.value,
            "preserves_contractual_boundaries": self.preserves_contractual_boundaries,
            "leaves": [leaf.to_dict() for leaf in self.leaves],
        }


# ---------------------------------------------------------------------------
# Section 25.2 — All 11 Required Public Functions
# ---------------------------------------------------------------------------


def get_composition_capabilities(composite: CompositeInstrument) -> frozenset[InstrumentCapability]:
    """Derive the unified capability set of a composite instrument from its own and component capabilities."""
    if not isinstance(composite, CompositeInstrument):
        raise TypeError("get_composition_capabilities requires a CompositeInstrument")

    caps: set[InstrumentCapability] = set(composite.capabilities)
    caps.update(
        {
            InstrumentCapability.COMPOSITE,
            InstrumentCapability.MULTI_LEG,
            InstrumentCapability.HAS_MULTIPLE_LEGS,
        }
    )

    child_caps: set[InstrumentCapability] = set()
    for comp in composite.components:
        if isinstance(comp, CompositeInstrument):
            child_caps.update(get_composition_capabilities(comp))
        else:
            child_caps.update(comp.capabilities)
            if comp.instrument_type in {InstrumentType.OPTION, InstrumentType.STRUCTURED}:
                child_caps.add(InstrumentCapability.NON_LINEAR)
            if comp.instrument_type is InstrumentType.PHYSICAL:
                child_caps.add(InstrumentCapability.PHYSICAL)
            if comp.instrument_type in {InstrumentType.FUTURE, InstrumentType.SWAP, InstrumentType.OPTION}:
                child_caps.add(InstrumentCapability.FINANCIAL)

    propagated = {
        InstrumentCapability.FINANCIAL,
        InstrumentCapability.PHYSICAL,
        InstrumentCapability.DERIVATIVE,
        InstrumentCapability.NON_LINEAR,
        InstrumentCapability.CONTINGENT,
        InstrumentCapability.ENTITLEMENT,
        InstrumentCapability.SERVICE,
        InstrumentCapability.CASH_SETTLEABLE,
        InstrumentCapability.PHYSICALLY_SETTLEABLE,
        InstrumentCapability.EXERCISABLE,
        InstrumentCapability.PATH_DEPENDENT,
        InstrumentCapability.PROVISIONALLY_PRICED,
        InstrumentCapability.HAS_UNDERLYING,
        InstrumentCapability.HAS_EXPIRY,
        InstrumentCapability.HAS_MATURITY,
        InstrumentCapability.HAS_DELIVERY_PERIOD,
        InstrumentCapability.HAS_FIXINGS,
        InstrumentCapability.HAS_CASHFLOWS,
        InstrumentCapability.HAS_PHYSICAL_OBLIGATIONS,
    }
    caps.update(child_caps & propagated)

    rule = composite.composition_rule.lower()
    if rule in {CompositionStructure.CONDITIONAL.value, CompositionStructure.CONTINGENT.value}:
        caps.add(InstrumentCapability.CONTINGENT)
        caps.add(InstrumentCapability.NON_LINEAR)

    # A composite with any non-linear or contingent component is NOT linear, and never single-leg
    caps.discard(InstrumentCapability.SINGLE_LEG)
    if InstrumentCapability.NON_LINEAR in caps or InstrumentCapability.CONTINGENT in caps:
        caps.discard(InstrumentCapability.LINEAR)
    elif InstrumentCapability.LINEAR in child_caps:
        caps.add(InstrumentCapability.LINEAR)

    return frozenset(caps)


def compose_instruments(
    components: Iterable[BaseInstrument],
    *,
    instrument_id: InstrumentId | str,
    specification_reference: SpecificationReference,
    version: InstrumentVersion | str = "1.0.0",
    structure: CompositionStructure | str = CompositionStructure.ADDITIVE,
    weights: Iterable[Decimal | Fraction | int | str] | None = None,
    instrument_type: InstrumentType | str | None = None,
    terms: InstrumentTerms | None = None,
    currency: str | None = None,
    require_compatible_dimensions: bool = False,
    condition_reference: str | None = None,
    lifecycle_reference: LifecycleReference | None = None,
    validate: bool = True,
) -> CompositeInstrument:
    """Assemble two or more instruments into an immutable :class:`CompositeInstrument` (Section 25.2)."""
    comp_tuple = tuple(components)
    if len(comp_tuple) < 2:
        raise ValueError("compose_instruments requires at least two component instruments")
    if any(not isinstance(c, BaseInstrument) for c in comp_tuple):
        raise TypeError("All components must be BaseInstrument instances")

    struct = _coerce_structure(structure)
    # Auto-tag NESTED if any component is itself a CompositeInstrument and default ADDITIVE was left
    if struct is CompositionStructure.ADDITIVE and any(isinstance(c, CompositeInstrument) for c in comp_tuple):
        struct = CompositionStructure.NESTED

    if weights is not None:
        w_tuple = tuple(_coerce_ratio(w, "weight") for w in weights)
        if len(w_tuple) != len(comp_tuple):
            raise ValueError(f"weights length ({len(w_tuple)}) must match components length ({len(comp_tuple)})")
        if any(w is None or w == 0 for w in w_tuple):
            raise ValueError("Composition weights must be non-zero exact Decimal or Fraction values")
    else:
        w_tuple = tuple(Decimal("1") for _ in comp_tuple)

    # Preserve component currencies without silently mixing unless multi-currency
    comp_currencies = {c for c in (_component_currency(comp) for comp in comp_tuple) if c is not None}
    resolved_cur = currency or (next(iter(comp_currencies)) if len(comp_currencies) == 1 else None)

    base_params: dict[str, Any] = dict(getattr(terms, "parameters", {}) or {}) if terms is not None else {}
    base_params["composition_structure"] = struct.value
    if condition_reference is not None:
        base_params["condition_reference"] = _text(condition_reference, "condition_reference")
    if len(comp_currencies) > 1:
        base_params["component_currencies"] = sorted(comp_currencies)

    if terms is not None:
        comp_terms = replace(terms, currency=terms.currency or resolved_cur, parameters=base_params)
    else:
        comp_terms = InstrumentTerms(currency=resolved_cur, parameters=base_params)

    itype = (
        (instrument_type if isinstance(instrument_type, InstrumentType) else InstrumentType(str(instrument_type).strip().lower()))
        if instrument_type is not None
        else _STRUCTURE_DEFAULT_INSTRUMENT_TYPE[struct]
    )

    prelim = CompositeInstrument(
        instrument_id=InstrumentId(instrument_id),
        instrument_type=itype,
        specification_reference=specification_reference,
        version=InstrumentVersion(version),
        terms=comp_terms,
        components=comp_tuple,
        component_weights=w_tuple,  # type: ignore[arg-type]
        composition_rule=struct.value,
        lifecycle_reference=lifecycle_reference,
    )
    derived_caps = get_composition_capabilities(prelim)
    composite = replace(prelim, capabilities=derived_caps)

    if validate:
        res = validate_composition(
            composite,
            require_compatible_dimensions=require_compatible_dimensions,
        )
        if not res.is_valid:
            msgs = "; ".join(i.message for i in res.issues if i.severity is ValidationSeverity.ERROR)
            raise ValueError(f"Invalid instrument composition {composite.instrument_id}: {msgs}")
    return composite


def compose_legs(
    legs: Iterable[InstrumentLeg],
    *,
    composition_id: str | None = None,
    role: str = "composite",
    structure: CompositionStructure | str = CompositionStructure.ADDITIVE,
    direction: str = "long",
    ratio: Decimal | Fraction = Decimal("1"),
    require_compatible_dimensions: bool = False,
) -> InstrumentLeg:
    """Assemble multiple :class:`InstrumentLeg` components preserving leg identities, directions, and references."""
    leg_tuple = tuple(legs)
    if len(leg_tuple) < 2:
        raise ValueError("compose_legs requires at least two InstrumentLeg instances")
    if any(not isinstance(lg, InstrumentLeg) for lg in leg_tuple):
        raise TypeError("compose_legs requires InstrumentLeg instances")

    struct = _coerce_structure(structure)
    seen_ids: set[str] = set()
    for lg in leg_tuple:
        lid = str(lg.leg_id)
        if lid in seen_ids:
            raise ValueError(f"Duplicate leg_id {lid!r} in leg composition")
        seen_ids.add(lid)

    if require_compatible_dimensions:
        dims = {
            _classify_unit_dimension(lg.quantity.unit)
            for lg in leg_tuple
            if lg.quantity is not None and lg.quantity.unit is not None
        }
        dims.discard(None)
        if len(dims) > 1:
            raise ValueError(f"Incompatible dimensional arithmetic across composed legs: {sorted(dims)}")

    parent = _compose_leg_group(
        LegId(composition_id or f"COMP_LEG:{'_'.join(str(l.leg_id) for l in leg_tuple)}"),
        leg_tuple,
        role=role if role in {r.value for r in LegRole} else LegRole.CONTINGENT,
        direction=direction,
        ratio=ratio,
    )
    merged_params = dict(parent.parameters)
    merged_params["composition_structure"] = struct.value
    return replace(parent, parameters=merged_params)


def detect_composition_cycles(
    target: BaseInstrument | Iterable[BaseInstrument],
    *,
    context: Any = None,
    providers: Any = None,
) -> tuple[tuple[str, ...], ...]:
    """Detect circular compositions across both nested CompositeInstruments and linked references."""
    return detect_dependency_cycles(target, context=context, providers=providers)


def validate_composition(
    composite: CompositeInstrument | InstrumentLeg,
    *,
    require_compatible_dimensions: bool = False,
) -> InstrumentValidationResult:
    """Validate structural, dimensional, currency, and cycle integrity of a composition (Section 25.3)."""
    issues: list[InstrumentValidationIssue] = []

    if isinstance(composite, InstrumentLeg):
        children = composite.child_legs
        if len(children) < 2:
            issues.append(
                InstrumentValidationIssue(
                    code="COMPOSITION_TOO_FEW_LEGS",
                    message=f"Composite leg {composite.leg_id!r} must contain at least two child legs",
                    severity=ValidationSeverity.ERROR,
                    field_path="child_legs",
                )
            )
        seen_lids: set[str] = set()
        for lg in children:
            if str(lg.leg_id) in seen_lids:
                issues.append(
                    InstrumentValidationIssue(
                        code="DUPLICATE_LEG_ID",
                        message=f"Duplicate leg_id {lg.leg_id!r} in composite leg",
                        severity=ValidationSeverity.ERROR,
                        field_path="child_legs",
                    )
                )
            seen_lids.add(str(lg.leg_id))
        if require_compatible_dimensions:
            dims = {
                _classify_unit_dimension(lg.quantity.unit)
                for lg in children
                if lg.quantity is not None and lg.quantity.unit is not None
            }
            dims.discard(None)
            if len(dims) > 1:
                issues.append(
                    InstrumentValidationIssue(
                        code="INCOMPATIBLE_COMPOSITION_DIMENSIONS",
                        message=f"Incompatible unit dimensions in leg composition: {sorted(dims)}",
                        severity=ValidationSeverity.ERROR,
                        field_path="child_legs",
                    )
                )
        return InstrumentValidationResult(
            is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
            issues=tuple(issues),
        )

    if not isinstance(composite, CompositeInstrument):
        raise TypeError("validate_composition requires a CompositeInstrument or composite InstrumentLeg")

    # 1. Cycle detection
    cycles = detect_composition_cycles(composite)
    for cyc in cycles:
        issues.append(
            InstrumentValidationIssue(
                code="CIRCULAR_COMPOSITION",
                message=f"Circular instrument composition detected: {' -> '.join(cyc)}",
                severity=ValidationSeverity.ERROR,
                field_path="components",
            )
        )

    # 2. Weights integrity & structure-specific rules
    weights = composite.component_weights
    if any(w == 0 for w in weights):
        issues.append(
            InstrumentValidationIssue(
                code="ZERO_COMPOSITION_WEIGHT",
                message="Composition component weight cannot be zero",
                severity=ValidationSeverity.ERROR,
                field_path="component_weights",
            )
        )

    try:
        struct = _coerce_structure(composite.composition_rule)
    except ValueError:
        struct = CompositionStructure.ADDITIVE

    if struct is CompositionStructure.SIGNED:
        has_pos = any(w > 0 for w in weights)
        has_neg = any(w < 0 for w in weights)
        if not (has_pos and has_neg):
            issues.append(
                InstrumentValidationIssue(
                    code="SIGNED_COMPOSITION_SINGLE_SIGN",
                    message="Signed composition should combine opposite-signed weights (long and short components)",
                    severity=ValidationSeverity.WARNING,
                    field_path="component_weights",
                )
            )
    elif struct is CompositionStructure.CONDITIONAL:
        if not (composite.terms.parameters.get("condition_reference") or composite.terms.optionalities):
            issues.append(
                InstrumentValidationIssue(
                    code="CONDITIONAL_COMPOSITION_MISSING_CONDITION",
                    message="Conditional composition should declare condition_reference or optionality",
                    severity=ValidationSeverity.WARNING,
                    field_path="terms.parameters.condition_reference",
                )
            )
    elif struct is CompositionStructure.PHYSICAL_FINANCIAL:
        caps = get_composition_capabilities(composite)
        if not (InstrumentCapability.PHYSICAL in caps and InstrumentCapability.FINANCIAL in caps):
            issues.append(
                InstrumentValidationIssue(
                    code="PHYSICAL_FINANCIAL_MISSING_SIDE",
                    message="Physical-financial composition should combine both physical and financial components",
                    severity=ValidationSeverity.WARNING,
                    field_path="components",
                )
            )

    # 3. Dimensional arithmetic compatibility check via Core Units
    leaves = get_leaf_instruments(composite)
    leaf_units = [(_component_unit(leaf), str(leaf.instrument_id)) for leaf in leaves]
    dims_map: dict[str, list[str]] = {}
    for unit, iid in leaf_units:
        if unit is not None:
            dim = _classify_unit_dimension(unit)
            if dim is not None:
                dims_map.setdefault(dim, []).append(f"{iid}({unit})")

    if len(dims_map) > 1:
        dim_set = set(dims_map.keys())
        # Reject clearly invalid dimensional arithmetic when enforced or when combining unrelated non-commodity dimensions under ADDITIVE
        if require_compatible_dimensions or (
            struct is CompositionStructure.ADDITIVE and not (dim_set <= {"mass", "volume", "energy"})
        ):
            issues.append(
                InstrumentValidationIssue(
                    code="INCOMPATIBLE_COMPOSITION_DIMENSIONS",
                    message=f"Incompatible dimensional arithmetic across components: {dims_map}",
                    severity=ValidationSeverity.ERROR,
                    field_path="components",
                )
            )

    # 4. Multi-currency check (never silently combine different currencies without acknowledgement or FX)
    currencies = {c for c in (_component_currency(leaf) for leaf in leaves) if c is not None}
    if len(currencies) > 1 and struct is not CompositionStructure.MULTI_CURRENCY and not composite.terms.parameters.get("fx_reference"):
        issues.append(
            InstrumentValidationIssue(
                code="MULTI_CURRENCY_COMPOSITION_NO_FX",
                message=(
                    f"Composite mixes currencies {sorted(currencies)} without MULTI_CURRENCY structure "
                    "or explicit fx_reference"
                ),
                severity=ValidationSeverity.WARNING,
                field_path="terms.parameters.fx_reference",
            )
        )

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
    )


def get_leaf_instruments(target: BaseInstrument) -> tuple[BaseInstrument, ...]:
    """Return all leaf (non-composite) instruments in deterministic depth-first order."""
    if not isinstance(target, BaseInstrument):
        raise TypeError("get_leaf_instruments requires a BaseInstrument")
    if not isinstance(target, CompositeInstrument):
        return (target,)
    leaves: list[BaseInstrument] = []
    for comp in target.components:
        leaves.extend(get_leaf_instruments(comp))
    return tuple(leaves)


def flatten_composition(target: BaseInstrument) -> FlattenedComposition:
    """Flatten nested compositions into effective-weighted leaves while preserving original legal boundaries."""
    if not isinstance(target, BaseInstrument):
        raise TypeError("flatten_composition requires a BaseInstrument")

    try:
        struct = (
            _coerce_structure(target.composition_rule)
            if isinstance(target, CompositeInstrument)
            else CompositionStructure.ADDITIVE
        )
    except ValueError:
        struct = CompositionStructure.ADDITIVE

    leaves: list[FlattenedComponent] = []

    def _walk(inst: BaseInstrument, weight: Decimal | Fraction, path: tuple[str, ...]) -> None:
        current_path = path + (str(inst.instrument_id),)
        if isinstance(inst, CompositeInstrument):
            for child, child_w in zip(inst.components, inst.component_weights, strict=True):
                _walk(child, _mul_exact(weight, child_w), current_path)
        else:
            leaves.append(
                FlattenedComponent(
                    component=inst,
                    effective_weight=weight,
                    path=current_path,
                    direction="short" if weight < 0 else "long",
                    lifecycle_reference=inst.lifecycle_reference,
                    currency=_component_currency(inst),
                    unit=_component_unit(inst),
                )
            )

    _walk(target, Decimal("1"), ())
    return FlattenedComposition(
        original_composite=target,
        leaves=tuple(leaves),
        structure=struct,
        preserves_contractual_boundaries=True,
    )


def scale_composition(
    composite: CompositeInstrument,
    factor: Decimal | Fraction | int | str,
    *,
    instrument_id: InstrumentId | str | None = None,
) -> CompositeInstrument:
    """Return a new immutable composite with every weight multiplied by exact ``factor``."""
    if not isinstance(composite, CompositeInstrument):
        raise TypeError("scale_composition requires a CompositeInstrument")
    scale = _coerce_ratio(factor, "factor")
    if scale is None or scale == 0:
        raise ValueError("scale_composition factor must be non-zero")
    new_weights = tuple(_mul_exact(w, scale) for w in composite.component_weights)
    return replace(
        composite,
        instrument_id=InstrumentId(instrument_id) if instrument_id is not None else composite.instrument_id,
        component_weights=new_weights,
    )


def reverse_composition(
    composite: CompositeInstrument,
    *,
    instrument_id: InstrumentId | str | None = None,
) -> CompositeInstrument:
    """Return a new immutable composite with all component signs reversed (long <-> short)."""
    if not isinstance(composite, CompositeInstrument):
        raise TypeError("reverse_composition requires a CompositeInstrument")
    return scale_composition(composite, Decimal("-1"), instrument_id=instrument_id)


def get_composition_dependencies(
    composite: CompositeInstrument,
    *,
    context: Any = None,
    providers: Any = None,
) -> tuple[InstrumentDependency, ...]:
    """Return all direct and transitive dependencies across a composite and its components."""
    if not isinstance(composite, CompositeInstrument):
        raise TypeError("get_composition_dependencies requires a CompositeInstrument")
    return get_transitive_dependencies(composite, context=context, providers=providers)


def normalise_composition(
    composite: CompositeInstrument,
    *,
    method: str = "unit_sum",
    target_scale: Decimal | Fraction | int | str = Decimal("1"),
    instrument_id: InstrumentId | str | None = None,
) -> CompositeInstrument:
    """Return a new immutable composite with exact normalised component weights.

    Supported methods:
    - ``"unit_sum"`` / ``"gross_one"``: scales by ``target_scale / sum(abs(w))``
      so gross absolute weights sum to ``target_scale`` while preserving signs.
    - ``"net_sum"``: scales by ``target_scale / sum(w)`` (rejects zero net sum).
    - ``"first_leg"``: scales by ``target_scale / abs(w[0])`` so the lead leg
      has magnitude ``target_scale`` (useful for crack/spark spreads).
    """
    if not isinstance(composite, CompositeInstrument):
        raise TypeError("normalise_composition requires a CompositeInstrument")
    scale_target = _coerce_ratio(target_scale, "target_scale")
    if scale_target is None or scale_target <= 0:
        raise ValueError("target_scale must be positive")

    m = _text(method, "method").lower()
    weights = composite.component_weights
    if m in {"unit_sum", "gross_one"}:
        denom: Decimal | Fraction = Decimal("0")
        for w in weights:
            denom = denom + abs(w) if not isinstance(denom, Fraction) and not isinstance(w, Fraction) else Fraction(denom) + abs(Fraction(w))
    elif m == "net_sum":
        denom = Decimal("0")
        for w in weights:
            denom = denom + w if not isinstance(denom, Fraction) and not isinstance(w, Fraction) else Fraction(denom) + Fraction(w)
    elif m == "first_leg":
        denom = abs(weights[0])
    else:
        raise ValueError(f"Unsupported normalisation method: {method!r}")

    if denom == 0:
        raise ValueError(f"Cannot normalise composition with zero denominator under method {m!r}")

    factor = _div_exact(scale_target, denom)
    return scale_composition(composite, factor, instrument_id=instrument_id)
