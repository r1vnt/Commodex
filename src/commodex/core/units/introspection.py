"""Conversion route introspection, required-metadata discovery, and failure explanation."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
import pint

from commodex.core.units.config import ConversionPolicy, resolve_conversion_policy
from commodex.core.units.registry import get_active_registry, parse_unit, validate_registry_quantity


@dataclass(frozen=True, slots=True)
class RequiredMetadataSpec:
    """Descriptor for an input parameter required or accepted by a conversion route."""

    parameter: str
    accepted_types: tuple[str, ...]
    reason: str
    required: bool = True


@dataclass(frozen=True, slots=True)
class ConversionRoutePlan:
    """Static and contextual route plan between ``source_unit`` and ``target_unit``."""

    source_unit: str
    target_unit: str
    supported: bool
    handler: str | None
    classification: str | None
    steps: tuple[str, ...]
    required_metadata: tuple[RequiredMetadataSpec, ...]
    missing_metadata: tuple[str, ...]
    policy_notes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ConversionExplanation:
    """Structured diagnostic explaining why a conversion succeeds or fails."""

    source_unit: str
    target_unit: str
    convertible: bool
    error_code: str | None
    summary: str
    remediation: tuple[str, ...]
    missing_metadata: tuple[str, ...]


def _instrument_dims_of(unit: pint.Unit) -> list[str]:
    return [dim for dim in unit.dimensionality if dim.startswith("[instrument_")]


def _resolve_endpoint(expr: str | pint.Unit | pint.Quantity) -> pint.Unit:
    reg = get_active_registry()
    if isinstance(expr, pint.Quantity):
        validate_registry_quantity(expr, registry=reg)
        return expr.units
    if isinstance(expr, pint.Unit):
        validate_registry_quantity(expr, registry=reg)
        return expr
    return parse_unit(expr, registry=reg)


def _currency_code_of(unit: pint.Unit, reg: pint.UnitRegistry) -> str | None:
    from commodex.core.units.conversions import _numerator_currency_iso

    if any(dim.startswith("[currency_") for dim in unit.dimensionality):
        return _numerator_currency_iso(reg.Quantity(1, unit))
    return None


def _physical_denominator(unit: pint.Unit, reg: pint.UnitRegistry) -> pint.Unit:
    from commodex.core.units.conversions import _split_ratio_units

    if any(dim.startswith("[currency_") for dim in unit.dimensionality):
        _, den = _split_ratio_units(unit)
        return den
    return unit


def discover_required_metadata(
    source_unit: str | pint.Unit | pint.Quantity,
    target_unit: str | pint.Unit | pint.Quantity,
    *,
    policy: ConversionPolicy | str | None = None,
    strict: bool | None = None,
) -> tuple[RequiredMetadataSpec, ...]:
    """Automatically discover the domain metadata required to convert between two units."""
    from commodex.core.units.conversions import _classify_pressure_datum, _ore_mass_factor

    reg = get_active_registry()
    active_policy = resolve_conversion_policy(policy=policy, strict=strict)
    src = _resolve_endpoint(source_unit)
    dst = _resolve_endpoint(target_unit)

    specs: list[RequiredMetadataSpec] = []
    src_ccy = _currency_code_of(src, reg)
    dst_ccy = _currency_code_of(dst, reg)
    if (src_ccy is None) != (dst_ccy is None):
        return ()
    if src_ccy is not None and dst_ccy is not None and src_ccy != dst_ccy:
        specs.append(
            RequiredMetadataSpec(
                parameter="rates",
                accepted_types=("Mapping[str, Decimal | float]", "FXRateSet"),
                reason=f"Cross-currency conversion {src_ccy} -> {dst_ccy} requires FX rates.",
                required=True,
            )
        )

    src_phys = _physical_denominator(src, reg) if src_ccy else src
    dst_phys = _physical_denominator(dst, reg) if dst_ccy else dst
    s_dim = src_phys.dimensionality
    d_dim = dst_phys.dimensionality

    pressure_dim = reg.pascal.dimensionality
    if s_dim == pressure_dim and d_dim == pressure_dim:
        s_dat = _classify_pressure_datum(src_phys)
        d_dat = _classify_pressure_datum(dst_phys)
        if s_dat != d_dat:
            specs.append(
                RequiredMetadataSpec(
                    parameter="p_atm",
                    accepted_types=("Quantity", "Decimal", "float"),
                    reason="Gauge/absolute pressure datum shift uses local barometric pressure (defaults to 101325 Pa).",
                    required=False,
                )
            )
        return tuple(specs)

    # Bulk ore moisture / contained / payable basis check
    try:
        _, s_exp, s_basis = _ore_mass_factor(src_phys)
        _, d_exp, d_basis = _ore_mass_factor(dst_phys)
    except Exception:
        s_exp = d_exp = 0
        s_basis = d_basis = None

    if s_exp == d_exp and s_basis and d_basis and s_basis != d_basis:
        if "wet" in (s_basis, d_basis):
            specs.append(
                RequiredMetadataSpec(
                    parameter="moisture_fraction",
                    accepted_types=("Decimal", "float", "OreAssay", "BulkOreAssay", "MaterialComposition"),
                    reason=f"Bulk basis change ({s_basis} <-> {d_basis}) requires moisture fraction.",
                    required=True,
                )
            )
        if "contained" in (s_basis, d_basis):
            specs.append(
                RequiredMetadataSpec(
                    parameter="grade",
                    accepted_types=("Decimal", "float", "OreAssay", "BulkOreAssay", "MaterialComposition"),
                    reason=f"Contained-metal conversion ({s_basis} <-> {d_basis}) requires dry-basis grade.",
                    required=True,
                )
            )
        if "payable" in (s_basis, d_basis):
            specs.append(
                RequiredMetadataSpec(
                    parameter="assay",
                    accepted_types=("OreAssay", "MaterialSpec"),
                    reason="Payable-metal conversion requires smelter recovery/deduction terms.",
                    required=True,
                )
            )
        return tuple(specs)

    if s_dim == d_dim and reg._semantic_tags(src_phys._units) == reg._semantic_tags(dst_phys._units):
        return tuple(specs)

    vol_dim = (reg.meter ** 3).dimensionality
    mass_dim = reg.kilogram.dimensionality
    energy_dim = reg.joule.dimensionality
    th_energy_dim = reg.MWh_th.dimensionality
    el_energy_dim = reg.MWh_e.dimensionality
    energy_dims = (energy_dim, th_energy_dim, el_energy_dim)
    mol_dim = reg.mole.dimensionality

    # Electrical vs thermal generation
    if s_dim in energy_dims and d_dim in energy_dims and s_dim != d_dim:
        if (s_dim == el_energy_dim) != (d_dim == el_energy_dim):
            specs.append(
                RequiredMetadataSpec(
                    parameter="energy_process",
                    accepted_types=("GenerationProcess",),
                    reason="Crossing thermal and electrical energy roles requires an explicit GenerationProcess efficiency or heat rate.",
                    required=True,
                )
            )
        return tuple(specs)

    s_gas = len(s_dim) == 1 and "gas_volume" in next(iter(s_dim))
    d_gas = len(d_dim) == 1 and "gas_volume" in next(iter(d_dim))

    if (s_gas and d_gas) or ((s_gas and d_dim == vol_dim) or (d_gas and s_dim == vol_dim)):
        specs.append(
            RequiredMetadataSpec(
                parameter="source_reference",
                accepted_types=("GasReferenceConditions",),
                reason="Gas metering state conversion requires contractual source_reference (T, P, Z, water fraction).",
                required=True,
            )
        )
        specs.append(
            RequiredMetadataSpec(
                parameter="target_reference",
                accepted_types=("GasReferenceConditions",),
                reason="Gas metering state conversion requires contractual target_reference (T, P, Z, water fraction).",
                required=True,
            )
        )
        return tuple(specs)

    if {s_dim, d_dim} == {vol_dim, mass_dim}:
        specs.append(
            RequiredMetadataSpec(
                parameter="assay",
                accepted_types=("CrudeAssay", "LiquidProductSpec", "GrainAssay", "MaterialProperties", "MaterialSpec"),
                reason="Volume <-> mass conversion requires material density or bulk test weight.",
                required=True,
            )
        )
    elif (s_dim in energy_dims or d_dim in energy_dims) and (
        mass_dim in (s_dim, d_dim) or vol_dim in (s_dim, d_dim) or mol_dim in (s_dim, d_dim) or s_gas or d_gas
    ):
        specs.append(
            RequiredMetadataSpec(
                parameter="assay",
                accepted_types=("GasAssay", "CoalAssay", "BiomassAssay", "BiofuelAssay", "HeatContentAssay"),
                reason=(
                    "Crossing to/from [energy] requires measured calorific data (HHV/LHV or GCV/NCV)"
                    + (" without empirical estimation under STRICT policy." if active_policy == ConversionPolicy.STRICT else ".")
                ),
                required=True,
            )
        )
        specs.append(
            RequiredMetadataSpec(
                parameter="basis",
                accepted_types=("Literal['lhv', 'hhv', 'ncv', 'gcv']",),
                reason="Select net (LHV/NCV) or gross (HHV/GCV) heating-value basis.",
                required=False,
            )
        )
    elif {s_dim, d_dim} == {mass_dim, mol_dim}:
        specs.append(
            RequiredMetadataSpec(
                parameter="assay",
                accepted_types=("ChemicalAssay", "PetrochemAssay", "MaterialProperties"),
                reason="Mass <-> molar conversion requires molecular weight.",
                required=True,
            )
        )
    return tuple(specs)


def explain_conversion(
    source_unit: str | pint.Unit | pint.Quantity,
    target_unit: str | pint.Unit | pint.Quantity,
    *,
    assay: Any = None,
    heat_content: Any = None,
    rates: Any = None,
    source_reference: Any = None,
    target_reference: Any = None,
    energy_process: Any = None,
    moisture_fraction: Any = None,
    grade: Any = None,
    observed_temp: Any = None,
    liquid_method: Any = None,
    liquid_observed_state: Any = None,
    policy: ConversionPolicy | str | None = None,
    strict: bool | None = None,
) -> ConversionExplanation:
    """Explain whether a conversion is supported and diagnose the exact reason if blocked."""
    from commodex.core.units.conversions import convert

    reg = get_active_registry()
    active_policy = resolve_conversion_policy(policy=policy, strict=strict)
    try:
        src = _resolve_endpoint(source_unit)
        dst = _resolve_endpoint(target_unit)
    except Exception as exc:
        return ConversionExplanation(
            source_unit=str(source_unit),
            target_unit=str(target_unit),
            convertible=False,
            error_code=type(exc).__name__,
            summary=f"Invalid unit expression: {exc}",
            remediation=("Supply valid registered Commodex unit strings.",),
            missing_metadata=(),
        )

    # Check non-fungible certificate / allowance dimensions first
    src_certs = _instrument_dims_of(src)
    dst_certs = _instrument_dims_of(dst)
    if (src_certs or dst_certs) and src.dimensionality != dst.dimensionality:
        return ConversionExplanation(
            source_unit=str(src),
            target_unit=str(dst),
            convertible=False,
            error_code="IncompatibleCommodityError",
            summary=(
                f"Environmental/regulatory instruments ({', '.join(src_certs or [str(src)])} vs "
                f"{', '.join(dst_certs or [str(dst)])}) are non-fungible across schemes or physical energy/mass."
            ),
            remediation=(
                "Keep distinct registry allowances/certificates in separate positions, or value both in currency via explicit market prices.",
            ),
            missing_metadata=(),
        )

    src_ccy = _currency_code_of(src, reg)
    dst_ccy = _currency_code_of(dst, reg)
    if (src_ccy is None) != (dst_ccy is None):
        return ConversionExplanation(
            source_unit=str(src),
            target_unit=str(dst),
            convertible=False,
            error_code="UnsupportedConversionError",
            summary=f"Cannot convert between a monetary unit ({src if src_ccy else dst}) and a purely physical unit ({dst if src_ccy else src}).",
            remediation=("Multiply or divide by an explicit commodity price quote (e.g. USD/bbl) rather than calling unit conversion.",),
            missing_metadata=(),
        )

    probe_qty = source_unit if isinstance(source_unit, pint.Quantity) else reg.Quantity(Decimal(1), src)
    reqs = discover_required_metadata(src, dst, policy=active_policy)
    provided = {
        "assay": assay is not None or heat_content is not None,
        "rates": rates is not None,
        "source_reference": source_reference is not None,
        "target_reference": target_reference is not None,
        "energy_process": energy_process is not None,
        "moisture_fraction": moisture_fraction is not None or assay is not None,
        "grade": grade is not None or assay is not None,
    }
    missing = tuple(r.parameter for r in reqs if r.required and not provided.get(r.parameter, False))

    try:
        convert(
            probe_qty,
            dst,
            assay=assay,
            heat_content=heat_content,
            rates=rates,
            source_reference=source_reference,
            target_reference=target_reference,
            energy_process=energy_process,
            moisture_fraction=moisture_fraction,
            grade=grade,
            observed_temp=observed_temp,
            liquid_method=liquid_method,
            liquid_observed_state=liquid_observed_state,
            policy=active_policy,
        )
        return ConversionExplanation(
            source_unit=str(src),
            target_unit=str(dst),
            convertible=True,
            error_code=None,
            summary=f"Conversion from {src} to {dst} is supported under policy={active_policy.value!r}.",
            remediation=(),
            missing_metadata=(),
        )
    except Exception as exc:
        remediations = [r.reason for r in reqs if r.parameter in missing]
        msg = str(exc)
        if "observed_temp" in msg:
            remediations.append("Supply explicit LiquidCorrectionMethod + LiquidState, or opt into policy='legacy' / strict=False.")
        elif "neutral pressure" in msg:
            remediations.append("Replace unqualified neutral pressure units (psi, bar, kPa) with explicit psia/psig, bara/barg, or kpaa/kpag.")
        elif "Supply at least one" in msg or "calorific" in msg.lower():
            remediations.append("Supply measured heating value via HeatContentAssay or gcv/ncv parameters.")
        elif not remediations:
            remediations.append("Provide an explicit domain assay or verify source and target dimensional compatibility.")
        return ConversionExplanation(
            source_unit=str(src),
            target_unit=str(dst),
            convertible=False,
            error_code=type(exc).__name__,
            summary=msg,
            remediation=tuple(dict.fromkeys(remediations)),
            missing_metadata=missing,
        )


def inspect_conversion_route(
    source_unit: str | pint.Unit | pint.Quantity,
    target_unit: str | pint.Unit | pint.Quantity,
    *,
    assay: Any = None,
    heat_content: Any = None,
    rates: Any = None,
    source_reference: Any = None,
    target_reference: Any = None,
    energy_process: Any = None,
    moisture_fraction: Any = None,
    grade: Any = None,
    observed_temp: Any = None,
    liquid_method: Any = None,
    liquid_observed_state: Any = None,
    policy: ConversionPolicy | str | None = None,
    strict: bool | None = None,
) -> ConversionRoutePlan:
    """Introspect the exact execution handler, conversion steps, classification, and required metadata."""
    from commodex.core.units.conversions import convert

    reg = get_active_registry()
    active_policy = resolve_conversion_policy(policy=policy, strict=strict)
    src = _resolve_endpoint(source_unit)
    dst = _resolve_endpoint(target_unit)
    reqs = discover_required_metadata(src, dst, policy=active_policy)
    probe_qty = source_unit if isinstance(source_unit, pint.Quantity) else reg.Quantity(Decimal(1), src)

    notes: list[str] = [f"active_policy={active_policy.value}"]
    try:
        meta = convert(
            probe_qty,
            dst,
            assay=assay,
            heat_content=heat_content,
            rates=rates,
            source_reference=source_reference,
            target_reference=target_reference,
            energy_process=energy_process,
            moisture_fraction=moisture_fraction,
            grade=grade,
            observed_temp=observed_temp,
            liquid_method=liquid_method,
            liquid_observed_state=liquid_observed_state,
            policy=active_policy,
            return_metadata=True,
        )
        if meta.estimated:
            notes.append("Result uses an indicative benchmark or empirical estimation.")
        notes.extend(meta.warnings)
        return ConversionRoutePlan(
            source_unit=str(src),
            target_unit=str(dst),
            supported=True,
            handler=meta.method,
            classification=meta.classification,
            steps=meta.conversion_path,
            required_metadata=reqs,
            missing_metadata=(),
            policy_notes=tuple(notes),
        )
    except Exception:
        expl = explain_conversion(
            source_unit,
            target_unit,
            assay=assay,
            heat_content=heat_content,
            rates=rates,
            source_reference=source_reference,
            target_reference=target_reference,
            energy_process=energy_process,
            moisture_fraction=moisture_fraction,
            grade=grade,
            observed_temp=observed_temp,
            liquid_method=liquid_method,
            liquid_observed_state=liquid_observed_state,
            policy=active_policy,
        )
        notes.extend(expl.remediation)
        return ConversionRoutePlan(
            source_unit=str(src),
            target_unit=str(dst),
            supported=False,
            handler=None,
            classification=None,
            steps=(),
            required_metadata=reqs,
            missing_metadata=expl.missing_metadata,
            policy_notes=tuple(notes),
        )


__all__ = (
    "ConversionExplanation",
    "ConversionRoutePlan",
    "RequiredMetadataSpec",
    "discover_required_metadata",
    "explain_conversion",
    "inspect_conversion_route",
)
