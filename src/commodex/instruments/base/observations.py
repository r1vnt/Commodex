"""Lightweight contractual observation-requirement interface for Base instruments (Section 24).

Declares *which* realised contractual observations (prices, fixings, FX rates,
metered quantities, nominations, storage inventory, quality assays, weather
observations, registry confirmations) an instrument requires for payoff or
settlement determination, bridging cleanly to the future ``instruments/observables/``
package without duplicating full observation-processing infrastructure.

Crucially excludes valuation-model inputs (such as implied volatility,
discount curves, or correlation matrices) from mandatory contractual payoff
observations.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Any

from ...core.units.registry import parse_unit
from ..lifecycle.fixing.types import ScheduledFixingSlot
from ..specifications.identifiers import _text
from .base import BaseInstrument, CompositeInstrument
from .context import InstrumentObservationContext
from .contract import InstrumentContract
from .enums import (
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    ObservationStatus,
    UnderlyingType,
    ValidationSeverity,
)
from .quantity import MeteredQuantity, NominatedQuantity
from .types import (
    InstrumentDependency,
    InstrumentLeg,
    InstrumentValidationIssue,
    InstrumentValidationResult,
    ObservationReference,
    ObservationRequirement,
)

__all__ = (
    "requirement_from_fixing",
    # Section 24.1 & 24.2 — Enums & Requirement Model
    "ObservationType",
    "MissingDataPolicy",
    "ObservationStatus",
    "ObservationReference",
    "ObservationRequirement",
    "VALUATION_MODEL_INPUT_TYPES",
    # Section 24.3 — All 4 required public functions
    "get_required_observations",
    "get_observation_dependencies",
    "get_missing_observation_requirements",
    "validate_observation_requirements",
)


# ---------------------------------------------------------------------------
# Section 24.1 — Contractual Observation Categories (14) & Missing-Data Policy
# ---------------------------------------------------------------------------


class ObservationType(StrEnum):
    """All 14 contractual observation categories (Section 24.1)."""

    TERMINAL_PRICE = "terminal_price"
    SETTLEMENT_PRICE = "settlement_price"
    PERIODIC_FIXING = "periodic_fixing"
    HISTORICAL_PRICE_PATH = "historical_price_path"
    BENCHMARK_AVERAGE = "benchmark_average"
    FX_FIXING = "fx_fixing"
    INTEREST_RATE = "interest_rate"
    METERED_QUANTITY = "metered_quantity"
    NOMINATION = "nomination"
    INVENTORY = "inventory"
    PRODUCTION_QUANTITY = "production_quantity"
    QUALITY_MEASUREMENT = "quality_measurement"
    WEATHER_OBSERVATION = "weather_observation"
    REGISTRY_CONFIRMATION = "registry_confirmation"


class MissingDataPolicy(StrEnum):
    """Contractual treatment when a required observation is unavailable."""

    FAIL = "fail"
    DEFER = "defer"
    FALLBACK = "fallback"
    PROVISIONAL = "provisional"
    CARRY_FORWARD = "carry_forward"
    CUSTOM = "custom"


VALUATION_MODEL_INPUT_TYPES: frozenset[str] = frozenset(
    {
        "implied_volatility",
        "volatility_surface",
        "vol_surface",
        "discount_curve",
        "yield_curve",
        "correlation_matrix",
        "forward_curve",
        "model_parameter",
        "greeks",
    }
)

_OBSERVATION_ALIASES: dict[str, ObservationType] = {
    "benchmark_fixing": ObservationType.PERIODIC_FIXING,
    "fixing": ObservationType.PERIODIC_FIXING,
    "spot_price": ObservationType.TERMINAL_PRICE,
    "terminal": ObservationType.TERMINAL_PRICE,
    "settlement": ObservationType.SETTLEMENT_PRICE,
    "path": ObservationType.HISTORICAL_PRICE_PATH,
    "price_path": ObservationType.HISTORICAL_PRICE_PATH,
    "average": ObservationType.BENCHMARK_AVERAGE,
    "averaging": ObservationType.BENCHMARK_AVERAGE,
    "fx": ObservationType.FX_FIXING,
    "fx_rate": ObservationType.FX_FIXING,
    "rate": ObservationType.INTEREST_RATE,
    "metered": ObservationType.METERED_QUANTITY,
    "nominated": ObservationType.NOMINATION,
    "storage_inventory": ObservationType.INVENTORY,
    "production": ObservationType.PRODUCTION_QUANTITY,
    "quality": ObservationType.QUALITY_MEASUREMENT,
    "assay": ObservationType.QUALITY_MEASUREMENT,
    "weather": ObservationType.WEATHER_OBSERVATION,
    "registry": ObservationType.REGISTRY_CONFIRMATION,
}

_SCHEDULED_OBSERVATION_TYPES: frozenset[ObservationType] = frozenset(
    {
        ObservationType.PERIODIC_FIXING,
        ObservationType.HISTORICAL_PRICE_PATH,
        ObservationType.BENCHMARK_AVERAGE,
    }
)

_PRICE_OBSERVATION_TYPES: frozenset[ObservationType] = frozenset(
    {
        ObservationType.TERMINAL_PRICE,
        ObservationType.SETTLEMENT_PRICE,
        ObservationType.PERIODIC_FIXING,
        ObservationType.HISTORICAL_PRICE_PATH,
        ObservationType.BENCHMARK_AVERAGE,
    }
)


def requirement_from_fixing(slot: ScheduledFixingSlot) -> ObservationRequirement:
    """Bind the expected benchmark and calendar without importing a realised price."""
    return ObservationRequirement(
        observation_type=ObservationType.PERIODIC_FIXING,
        requirement_id=str(slot.fixing_id), reference_id=slot.benchmark_id,
        calendar_id=slot.calendar_id,
    )


def _normalise_obs_type(raw: ObservationType | str) -> ObservationType | None:
    if isinstance(raw, ObservationType):
        return raw
    key = _text(str(raw), "observation_type").lower()
    if key in _OBSERVATION_ALIASES:
        return _OBSERVATION_ALIASES[key]
    try:
        return ObservationType(key)
    except ValueError:
        return None


def _dedupe_observations(items: Iterable[ObservationRequirement]) -> tuple[ObservationRequirement, ...]:
    seen: set[str] = set()
    ordered: list[ObservationRequirement] = []
    for item in items:
        oid = item.observation_id or item.requirement_id or item.reference_id
        assert oid is not None
        if oid not in seen:
            seen.add(oid)
            ordered.append(item)
    return tuple(ordered)


# ---------------------------------------------------------------------------
# Section 24.3 — All 4 Required Public Functions
# ---------------------------------------------------------------------------


def get_required_observations(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
    *,
    include_optional: bool = True,
) -> tuple[ObservationRequirement, ...]:
    """Return all contractual :class:`ObservationRequirement` declarations for an instrument, contract, or leg.

    Strictly identifies realised payoff and settlement observations (never
    injects valuation-model inputs such as implied volatility for vanilla options).
    """
    if isinstance(target, InstrumentLeg):
        out: list[ObservationRequirement] = []
        if target.underlying_reference is not None:
            u = target.underlying_reference
            ref_id = u.benchmark_id or u.reference_id
            obs_type = (
                ObservationType.PERIODIC_FIXING
                if target.role == "floating" or u.benchmark_id is not None
                else ObservationType.TERMINAL_PRICE
            )
            out.append(
                ObservationRequirement(
                    observation_id=f"LEG:{target.leg_id}:OBS:{ref_id}",
                    observable_reference=ref_id,
                    observation_type=obs_type.value,
                    required_unit=u.unit,
                    required_currency=target.currency or u.currency,
                    description=f"Contractual observation for leg {target.leg_id}",
                )
            )
        return _dedupe_observations(out)

    if isinstance(target, InstrumentContract):
        reqs: list[ObservationRequirement] = list(target.terms.observation_requirements)
        if target.instrument is not None:
            reqs.extend(get_required_observations(target.instrument, include_optional=include_optional))
        deduped = _dedupe_observations(reqs)
        return deduped if include_optional else tuple(r for r in deduped if r.required)

    if not isinstance(target, BaseInstrument):
        raise TypeError(f"Unsupported target for get_required_observations: {type(target).__name__}")

    reqs = list(target.terms.observation_requirements)

    # Nested CompositeInstrument delegates to components
    if isinstance(target, CompositeInstrument):
        for comp in target.components:
            reqs.extend(get_required_observations(comp, include_optional=include_optional))
        deduped = _dedupe_observations(reqs)
        return deduped if include_optional else tuple(r for r in deduped if r.required)

    # Derive structurally implied contractual observations when not already explicitly listed
    present_types = {_normalise_obs_type(r.observation_type) for r in reqs}
    prefix = str(target.instrument_id)
    terms = target.terms
    params = getattr(terms, "parameters", {}) or {}
    caps = target.capabilities
    itype = target.instrument_type
    cur = terms.currency
    sd = terms.settlement_definition
    cal_refs = target.get_calendar_references()
    cal_id = cal_refs[0].calendar_id if cal_refs else None
    primary_und = target.underlying_references[0] if target.underlying_references else None
    und_ref_id = (
        (primary_und.benchmark_id or str(primary_und.instrument_id or primary_und.reference_id))
        if primary_und is not None
        else prefix
    )
    und_unit = primary_und.unit if primary_und is not None else getattr(terms.quantity, "unit", None)

    # 1. Option: terminal price, path, or average — NEVER implied volatility!
    if itype is InstrumentType.OPTION:
        payoff_style = str(params.get("payoff_style") or "").strip().lower()
        if InstrumentCapability.PATH_DEPENDENT in caps or payoff_style in {"barrier", "lookback"}:
            if ObservationType.HISTORICAL_PRICE_PATH not in present_types:
                reqs.append(
                    ObservationRequirement(
                        observation_id=f"{prefix}:PRICE_PATH",
                        observable_reference=und_ref_id,
                        observation_type=ObservationType.HISTORICAL_PRICE_PATH.value,
                        observation_schedule_reference=params.get("observation_schedule_reference"),
                        required_unit=und_unit,
                        required_currency=cur,
                        calendar_id=cal_id,
                        missing_data_policy=MissingDataPolicy.FAIL.value,
                        description="Historical realised price path for path-dependent option",
                    )
                )
        elif payoff_style in {"asian", "average_price"} or InstrumentCapability.HAS_FIXINGS in caps:
            if ObservationType.BENCHMARK_AVERAGE not in present_types:
                reqs.append(
                    ObservationRequirement(
                        observation_id=f"{prefix}:BENCHMARK_AVERAGE",
                        observable_reference=und_ref_id,
                        observation_type=ObservationType.BENCHMARK_AVERAGE.value,
                        observation_schedule_reference=params.get("observation_schedule_reference"),
                        required_unit=und_unit,
                        required_currency=cur,
                        calendar_id=cal_id,
                        missing_data_policy=MissingDataPolicy.DEFER.value,
                        description="Benchmark averaging observations for Asian option",
                    )
                )
        else:
            if ObservationType.TERMINAL_PRICE not in present_types:
                reqs.append(
                    ObservationRequirement(
                        observation_id=f"{prefix}:TERMINAL_PRICE",
                        observable_reference=und_ref_id,
                        observation_type=ObservationType.TERMINAL_PRICE.value,
                        required_unit=und_unit,
                        required_currency=cur,
                        calendar_id=cal_id,
                        missing_data_policy=MissingDataPolicy.FAIL.value,
                        description="Realised terminal underlying price at option expiry",
                    )
                )

    # 2. Future: settlement price
    elif itype is InstrumentType.FUTURE:
        if ObservationType.SETTLEMENT_PRICE not in present_types:
            reqs.append(
                ObservationRequirement(
                    observation_id=f"{prefix}:SETTLEMENT_PRICE",
                    observable_reference=und_ref_id,
                    observation_type=ObservationType.SETTLEMENT_PRICE.value,
                    required_unit=und_unit,
                    required_currency=cur,
                    calendar_id=cal_id,
                    missing_data_policy=MissingDataPolicy.DEFER.value,
                    description="Official exchange settlement price",
                )
            )

    # 3. Swap / Index-linked: periodic fixing
    elif itype in {InstrumentType.SWAP, InstrumentType.INDEX_LINKED}:
        if ObservationType.PERIODIC_FIXING not in present_types:
            reqs.append(
                ObservationRequirement(
                    observation_id=f"{prefix}:PERIODIC_FIXING",
                    observable_reference=und_ref_id,
                    observation_type=ObservationType.PERIODIC_FIXING.value,
                    observation_schedule_reference=params.get("observation_schedule_reference"),
                    required_unit=und_unit,
                    required_currency=cur,
                    calendar_id=cal_id,
                    missing_data_policy=MissingDataPolicy.FALLBACK.value,
                    description="Periodic contractual benchmark fixing",
                )
            )

    # 4. Financing: interest rate
    elif itype is InstrumentType.FINANCING:
        if ObservationType.INTEREST_RATE not in present_types:
            reqs.append(
                ObservationRequirement(
                    observation_id=f"{prefix}:INTEREST_RATE",
                    observable_reference=str(params.get("rate_reference") or und_ref_id),
                    observation_type=ObservationType.INTEREST_RATE.value,
                    required_currency=cur,
                    calendar_id=cal_id,
                    missing_data_policy=MissingDataPolicy.FALLBACK.value,
                    description="Contractual financing interest rate reference",
                )
            )

    # 5. Storage: inventory
    elif itype is InstrumentType.STORAGE:
        if ObservationType.INVENTORY not in present_types:
            reqs.append(
                ObservationRequirement(
                    observation_id=f"{prefix}:INVENTORY",
                    observable_reference=str(params.get("inventory_reference") or f"{prefix}:STORAGE_INVENTORY"),
                    observation_type=ObservationType.INVENTORY.value,
                    required_unit=und_unit,
                    calendar_id=cal_id,
                    missing_data_policy=MissingDataPolicy.FAIL.value,
                    description="Storage working-gas / inventory measurement",
                )
            )

    # 6. Entitlement: registry confirmation
    elif itype is InstrumentType.ENTITLEMENT or InstrumentCapability.ENTITLEMENT in caps:
        if ObservationType.REGISTRY_CONFIRMATION not in present_types:
            reqs.append(
                ObservationRequirement(
                    observation_id=f"{prefix}:REGISTRY_CONFIRMATION",
                    observable_reference=str(params.get("registry_reference") or f"{prefix}:REGISTRY"),
                    observation_type=ObservationType.REGISTRY_CONFIRMATION.value,
                    calendar_id=cal_id,
                    missing_data_policy=MissingDataPolicy.DEFER.value,
                    description="Registry transfer or retirement confirmation",
                )
            )

    # 7. Weather underlying: weather observation
    for u in target.underlying_references:
        if u.underlying_type in {UnderlyingType.WEATHER_OBSERVATION, UnderlyingType.WEATHER_INDEX}:
            if ObservationType.WEATHER_OBSERVATION not in present_types:
                reqs.append(
                    ObservationRequirement(
                        observation_id=f"{prefix}:WEATHER:{u.reference_id}",
                        observable_reference=u.reference_id,
                        observation_type=ObservationType.WEATHER_OBSERVATION.value,
                        required_unit=u.unit,
                        calendar_id=u.metadata.get("calendar_id") or cal_id,
                        missing_data_policy=MissingDataPolicy.DEFER.value,
                        description="Contractual meteorological observation",
                    )
                )

    # 8. Cross-currency settlement: FX fixing
    fx_ref = params.get("fx_reference")
    settle_cur = sd.settlement_currency if sd is not None else None
    if (fx_ref or (settle_cur and cur and settle_cur != cur)) and ObservationType.FX_FIXING not in present_types:
        reqs.append(
            ObservationRequirement(
                observation_id=f"{prefix}:FX_FIXING",
                observable_reference=str(fx_ref or f"FX.{cur}.{settle_cur}"),
                observation_type=ObservationType.FX_FIXING.value,
                required_currency=settle_cur or cur,
                calendar_id=cal_id,
                missing_data_policy=MissingDataPolicy.FALLBACK.value,
                description="Contractual FX fixing for cross-currency settlement",
            )
        )

    # 9. Metered / Nominated quantity models
    if isinstance(terms.quantity, MeteredQuantity) and ObservationType.METERED_QUANTITY not in present_types:
        reqs.append(
            ObservationRequirement(
                observation_id=f"{prefix}:METERED_QUANTITY",
                observable_reference=f"{prefix}:METER",
                observation_type=ObservationType.METERED_QUANTITY.value,
                required_unit=terms.quantity.unit,
                calendar_id=cal_id,
                missing_data_policy=MissingDataPolicy.PROVISIONAL.value,
                description="Metered physical delivery quantity",
            )
        )
    if isinstance(terms.quantity, NominatedQuantity) and ObservationType.NOMINATION not in present_types:
        reqs.append(
            ObservationRequirement(
                observation_id=f"{prefix}:NOMINATION",
                observable_reference=f"{prefix}:NOMINATION_SCHEDULE",
                observation_type=ObservationType.NOMINATION.value,
                required_unit=terms.quantity.unit,
                calendar_id=cal_id,
                missing_data_policy=MissingDataPolicy.FAIL.value,
                description="Confirmed physical energy nomination",
            )
        )

    # 10. Provisional physical quality / assay measurement
    if InstrumentCapability.PROVISIONALLY_PRICED in caps and ObservationType.QUALITY_MEASUREMENT not in present_types:
        reqs.append(
            ObservationRequirement(
                observation_id=f"{prefix}:QUALITY_MEASUREMENT",
                observable_reference=str(params.get("assay_reference") or f"{prefix}:ASSAY"),
                observation_type=ObservationType.QUALITY_MEASUREMENT.value,
                missing_data_policy=MissingDataPolicy.PROVISIONAL.value,
                description="Physical quality / final assay measurement",
            )
        )

    deduped = _dedupe_observations(reqs)
    return deduped if include_optional else tuple(r for r in deduped if r.required)


def get_observation_dependencies(
    target: BaseInstrument | InstrumentContract | InstrumentLeg | Iterable[ObservationRequirement],
) -> tuple[InstrumentDependency, ...]:
    """Return upstream :class:`InstrumentDependency` declarations implied by contractual observations."""
    reqs = (
        get_required_observations(target)
        if isinstance(target, (BaseInstrument, InstrumentContract, InstrumentLeg))
        else tuple(target)
    )
    deps: list[InstrumentDependency] = []
    seen: set[tuple[str, str]] = set()

    def _add(dep: InstrumentDependency) -> None:
        key = (dep.dependency_type, dep.target_id)
        if key not in seen:
            seen.add(key)
            deps.append(dep)

    for req in reqs:
        norm = _normalise_obs_type(req.observation_type)
        ref_id = req.reference_id
        assert ref_id is not None
        dtype = DependencyType.FX if norm is ObservationType.FX_FIXING else DependencyType.OBSERVATION
        _add(
            InstrumentDependency(
                dependency_id=f"OBS:{req.observation_id}",
                dependency_type=dtype.value,
                target_id=ref_id,
                required=req.required,
                description=req.description or f"Contractual observation ({req.observation_type})",
            )
        )
        if req.observation_reference is not None and req.observation_reference.benchmark_id:
            _add(
                InstrumentDependency(
                    dependency_id=f"BM:{req.observation_reference.benchmark_id}",
                    dependency_type=DependencyType.BENCHMARK.value,
                    target_id=req.observation_reference.benchmark_id,
                    required=req.required,
                )
            )
        cal_id = req.calendar_id or (req.observation_reference.calendar_id if req.observation_reference is not None else None)
        if cal_id:
            _add(
                InstrumentDependency(
                    dependency_id=f"CAL:{cal_id}",
                    dependency_type=DependencyType.CALENDAR.value,
                    target_id=cal_id,
                    required=req.required,
                    description=f"Observation calendar for {req.observation_id}",
                )
            )
        if req.observation_schedule_reference:
            _add(
                InstrumentDependency(
                    dependency_id=f"LC:{req.observation_schedule_reference}",
                    dependency_type=DependencyType.LIFECYCLE.value,
                    target_id=req.observation_schedule_reference,
                    required=req.required,
                    description=f"Observation schedule for {req.observation_id}",
                )
            )
    return tuple(deps)


def get_missing_observation_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentLeg | Iterable[ObservationRequirement],
    supplied_observations: Mapping[str, Any] | Iterable[str] | None = None,
    *,
    context: InstrumentObservationContext | None = None,
    required_only: bool = False,
) -> tuple[ObservationRequirement, ...]:
    """Return observation requirements that are not satisfied by supplied observations or context."""
    reqs = (
        get_required_observations(target, include_optional=not required_only)
        if isinstance(target, (BaseInstrument, InstrumentContract, InstrumentLeg))
        else tuple(r for r in target if (not required_only or r.required))
    )

    available_keys: set[str] = set()
    if isinstance(supplied_observations, Mapping):
        for k, v in supplied_observations.items():
            if v is not None:
                available_keys.add(str(k))
    elif supplied_observations is not None:
        available_keys.update(str(k) for k in supplied_observations)

    provider = getattr(context, "observation_provider", None) if context is not None else None
    missing: list[ObservationRequirement] = []

    for req in reqs:
        candidates = {
            k
            for k in (
                req.observation_id,
                req.requirement_id,
                req.reference_id,
                req.observation_reference.observation_id if req.observation_reference is not None else None,
            )
            if k is not None
        }
        if candidates & available_keys:
            continue

        # Check optional context observation_provider lazily
        found_in_provider = False
        if provider is not None:
            for key in sorted(candidates):
                for m in ("get_observation", "resolve", "get"):
                    fn = getattr(provider, m, None)
                    if callable(fn):
                        try:
                            val = fn(key)
                            if val is not None:
                                found_in_provider = True
                                break
                        except Exception:
                            continue
                if found_in_provider:
                    break
        if not found_in_provider:
            missing.append(req)

    return tuple(missing)


def validate_observation_requirements(
    target: BaseInstrument | InstrumentContract | InstrumentLeg,
    *,
    requirements: Iterable[ObservationRequirement] | None = None,
) -> InstrumentValidationResult:
    """Validate contractual observation requirements and reject valuation-model inputs as mandatory observations."""
    reqs = tuple(requirements) if requirements is not None else get_required_observations(target)
    issues: list[InstrumentValidationIssue] = []

    seen_ids: set[str] = set()
    for req in reqs:
        oid = req.observation_id or req.requirement_id or ""
        if oid in seen_ids:
            issues.append(
                InstrumentValidationIssue(
                    code="DUPLICATE_OBSERVATION_REQUIREMENT_ID",
                    message=f"Duplicate observation_id {oid!r}",
                    severity=ValidationSeverity.ERROR,
                    field_path=f"observations.{oid}",
                )
            )
        seen_ids.add(oid)

        # Explicitly reject valuation-model inputs (e.g. implied volatility) as mandatory contractual observations!
        if req.observation_type in VALUATION_MODEL_INPUT_TYPES and req.required:
            issues.append(
                InstrumentValidationIssue(
                    code="VALUATION_INPUT_AS_CONTRACTUAL_OBSERVATION",
                    message=(
                        f"Observation {oid!r} has type {req.observation_type!r}, which is a valuation-model input "
                        "rather than a mandatory realised contractual payoff observation"
                    ),
                    severity=ValidationSeverity.ERROR,
                    field_path=f"observations.{oid}.observation_type",
                )
            )
            continue

        norm = _normalise_obs_type(req.observation_type)
        if norm is None:
            issues.append(
                InstrumentValidationIssue(
                    code="UNKNOWN_OBSERVATION_TYPE",
                    message=f"Unrecognised contractual observation_type {req.observation_type!r}",
                    severity=ValidationSeverity.WARNING,
                    field_path=f"observations.{oid}.observation_type",
                )
            )

        if req.missing_data_policy is not None:
            try:
                MissingDataPolicy(req.missing_data_policy)
            except ValueError:
                issues.append(
                    InstrumentValidationIssue(
                        code="INVALID_MISSING_DATA_POLICY",
                        message=f"Invalid missing_data_policy {req.missing_data_policy!r} on observation {oid!r}",
                        severity=ValidationSeverity.ERROR,
                        field_path=f"observations.{oid}.missing_data_policy",
                    )
                )

        if req.required_unit is not None:
            try:
                parse_unit(req.required_unit)
            except Exception:
                issues.append(
                    InstrumentValidationIssue(
                        code="UNREGISTERED_OBSERVATION_UNIT",
                        message=f"Observation unit {req.required_unit!r} on {oid!r} is not a registered Core Unit",
                        severity=ValidationSeverity.WARNING,
                        field_path=f"observations.{oid}.required_unit",
                    )
                )

        if norm in _PRICE_OBSERVATION_TYPES and req.required_currency is None:
            issues.append(
                InstrumentValidationIssue(
                    code="PRICE_OBSERVATION_MISSING_CURRENCY",
                    message=f"Price observation {oid!r} ({norm.value}) should specify required_currency",
                    severity=ValidationSeverity.WARNING,
                    field_path=f"observations.{oid}.required_currency",
                )
            )

        if norm in _SCHEDULED_OBSERVATION_TYPES and not (req.observation_schedule_reference or req.calendar_id):
            issues.append(
                InstrumentValidationIssue(
                    code="SCHEDULED_OBSERVATION_MISSING_SCHEDULE",
                    message=(
                        f"Scheduled observation {oid!r} ({norm.value}) should specify "
                        "observation_schedule_reference or calendar_id"
                    ),
                    severity=ValidationSeverity.WARNING,
                    field_path=f"observations.{oid}.observation_schedule_reference",
                )
            )

    return InstrumentValidationResult(
        is_valid=not any(i.severity is ValidationSeverity.ERROR for i in issues),
        issues=tuple(issues),
    )
