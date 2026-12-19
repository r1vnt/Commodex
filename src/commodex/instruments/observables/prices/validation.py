"""Validation for commodity price observations, units, currencies, and fixing eligibility (Section 7.4)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ....core.conventions.quotation.negative_prices import PriceBounds
from ....core.units.registry import parse_unit
from .enums import ContractualFixingEligibility, PriceSourceKind, PriceType
from .negative_prices import validate_price_observation_bounds
from .types import PriceObservation

__all__ = (
    "PriceValidationIssue",
    "PriceValidationResult",
    "validate_price_observation",
    "validate_price_series",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceValidationIssue:
    """Structured diagnostic emitted during price observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceValidationResult:
    """Immutable validation report for price observations."""

    is_valid: bool
    issues: tuple[PriceValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid


def validate_price_observation(
    obs: PriceObservation,
    *,
    bounds: PriceBounds | None = None,
    require_official_fixing: bool = False,
    allow_provisional: bool = False,
    require_registered_unit: bool = False,
    require_delivery_period: bool = False,
    require_methodology: bool = False,
) -> PriceValidationResult:
    """Validate a :class:`PriceObservation` across units, currencies, bounds, and official-fixing rules."""
    if not isinstance(obs, PriceObservation):
        raise TypeError("obs must be a PriceObservation")
    issues: list[PriceValidationIssue] = []

    # 1. Currency & minor-unit scale consistency
    if len(obs.currency) < 3 or len(obs.currency) > 6 or not obs.currency.isalpha():
        issues.append(
            PriceValidationIssue(
                code="INVALID_CURRENCY_CODE",
                message=f"Currency {obs.currency!r} is not a valid 3-6 letter currency/minor-unit code",
                field_path="currency",
            )
        )
    if obs.is_minor_unit_quoted and obs.major_currency is None:
        issues.append(
            PriceValidationIssue(
                code="MINOR_UNIT_MISSING_MAJOR_CURRENCY",
                message=(
                    f"Minor-unit price ({obs.currency}, scale={obs.quotation_scale_factor}) "
                    "requires explicit major_currency or price_scale"
                ),
                field_path="major_currency",
            )
        )

    # 2. Core Units validation of quotation_unit
    try:
        parse_unit(obs.quotation_unit)
    except Exception:
        issues.append(
            PriceValidationIssue(
                code="UNREGISTERED_QUOTATION_UNIT",
                message=f"Quotation unit {obs.quotation_unit!r} is not registered in Core Units",
                severity="error" if require_registered_unit else "warning",
                field_path="quotation_unit",
            )
        )

    # 3. Negative/zero price bounds check
    if bounds is not None:
        try:
            validate_price_observation_bounds(obs, bounds)
        except ValueError as exc:
            issues.append(
                PriceValidationIssue(
                    code="PRICE_BOUNDS_VIOLATION",
                    message=str(exc),
                    field_path="amount",
                )
            )

    # 4. Official contractual fixing guard (never let indicative/model-derived prices silently substitute!)
    if require_official_fixing:
        elig = obs.fixing_eligibility
        if elig is ContractualFixingEligibility.INDICATIVE_ONLY:
            issues.append(
                PriceValidationIssue(
                    code="NON_OFFICIAL_PRICE_FOR_FIXING",
                    message=(
                        f"Indicative or model-derived price {obs.observation_id!r} "
                        f"(price_type={obs.price_type.value}, source_kind={obs.source_kind.value}) "
                        "cannot substitute for an official contractual fixing"
                    ),
                    field_path="source_kind",
                )
            )
        elif elig is ContractualFixingEligibility.INELIGIBLE:
            issues.append(
                PriceValidationIssue(
                    code="INELIGIBLE_PRICE_FOR_FIXING",
                    message=f"Unavailable or withdrawn price {obs.observation_id!r} is ineligible as a fixing",
                    field_path="status",
                )
            )
        elif elig is ContractualFixingEligibility.PROVISIONAL_ONLY and not allow_provisional:
            issues.append(
                PriceValidationIssue(
                    code="PROVISIONAL_PRICE_NOT_FINAL_FIXING",
                    message=f"Preliminary/provisional price {obs.observation_id!r} requires finalisation",
                    field_path="status",
                )
            )

    # 5. Delivery-period & methodology attribution
    if require_delivery_period and obs.delivery_period is None:
        issues.append(
            PriceValidationIssue(
                code="MISSING_DELIVERY_PERIOD",
                message=f"Price {obs.observation_id!r} requires delivery_period attribution",
                field_path="delivery_period",
            )
        )
    if (require_methodology or obs.price_type is PriceType.ASSESSMENT) and obs.methodology_reference is None:
        issues.append(
            PriceValidationIssue(
                code="MISSING_METHODOLOGY_REFERENCE",
                message=f"Assessment price {obs.observation_id!r} should declare methodology_reference",
                severity="error" if require_methodology else "warning",
                field_path="methodology_reference",
            )
        )

    return PriceValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_price_series(
    observations: Iterable[PriceObservation],
    *,
    require_consistent_currency: bool = True,
    require_consistent_unit: bool = True,
    require_official_fixing: bool = False,
) -> PriceValidationResult:
    """Validate a sequence of :class:`PriceObservation` records for consistency and eligibility."""
    items = tuple(observations)
    issues: list[PriceValidationIssue] = []
    currencies: set[str] = set()
    units: set[str] = set()

    for idx, obs in enumerate(items):
        res = validate_price_observation(obs, require_official_fixing=require_official_fixing)
        for iss in res.issues:
            issues.append(
                PriceValidationIssue(
                    code=iss.code,
                    message=f"[{idx}] {iss.message}",
                    severity=iss.severity,
                    field_path=f"[{idx}].{iss.field_path}" if iss.field_path else f"[{idx}]",
                )
            )
        currencies.add(obs.currency)
        units.add(obs.quotation_unit.lower())

    if require_consistent_currency and len(currencies) > 1:
        issues.append(
            PriceValidationIssue(
                code="INCONSISTENT_SERIES_CURRENCIES",
                message=f"Price series mixes currencies: {sorted(currencies)}",
                field_path="currency",
            )
        )
    if require_consistent_unit and len(units) > 1:
        issues.append(
            PriceValidationIssue(
                code="INCONSISTENT_SERIES_UNITS",
                message=f"Price series mixes quotation units: {sorted(units)}",
                field_path="quotation_unit",
            )
        )

    return PriceValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
