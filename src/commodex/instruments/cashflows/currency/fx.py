"""Strict FX fixing resolution, direct/inverse/triangulated conversion, contractual fixed rates, and cashflow FX conversion."""

from __future__ import annotations

from ..exceptions import InvalidFXConversionError

from collections import deque
from dataclasses import dataclass, field, replace
from datetime import date, timezone
from decimal import Decimal
from enum import StrEnum

from ....core.units.currencies import FXFixing, FXRateSet
from ...specifications.identifiers import _text
from ..amounts import (
    AmountPrecisionPolicy,
    AmountProvenance,
    AnyCashFlowAmount,
    KnownAmount,
    UnresolvedAmount,
    ZeroAmount,
)
from ..base import CashFlow
from ..enums import CashFlowStatus
from ..identifiers import AgreementId, CashFlowId, CurrencyCode
from ..money import Money, _exact_decimal, resolve_currency_unit
from .roles import CurrencyRole
from .rounding import RoundingAuditRecord, RoundingLevel, RoundingSchedule

__all__ = (
    "FXRateBasis",
    "ContractualFixedFXRate",
    "FXFixingRequirement",
    "TriangulationLeg",
    "FXConversionResult",
    "CashFlowFXConversionOutcome",
    "resolve_fx_conversion",
    "convert_cashflow_currency",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class FXRateBasis(StrEnum):
    """How an FX conversion factor was established."""

    SAME_CURRENCY = "same_currency"
    DIRECT = "direct"
    INVERSE = "inverse"
    TRIANGULATED = "triangulated"
    CONTRACTUALLY_FIXED = "contractually_fixed"


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractualFixedFXRate:
    """Contractually agreed fixed exchange rate (``1 base_currency = rate quote_currency``)."""

    base_currency: CurrencyCode
    quote_currency: CurrencyCode
    rate: Decimal
    agreement_id: AgreementId | None = None
    clause_reference: str | None = None
    effective_date: date | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        base_res = resolve_currency_unit(self.base_currency)
        quote_res = resolve_currency_unit(self.quote_currency)
        if base_res.is_fractional or quote_res.is_fractional:
            raise InvalidFXConversionError("ContractualFixedFXRate must use major ISO currency codes")
        if base_res.major_currency == quote_res.major_currency:
            raise InvalidFXConversionError("ContractualFixedFXRate requires two distinct currencies")
        r = _exact_decimal(self.rate, "ContractualFixedFXRate.rate")
        if r <= _ZERO:
            raise InvalidFXConversionError(f"ContractualFixedFXRate.rate must be positive, got {r}")
        object.__setattr__(self, "base_currency", base_res.major_currency)
        object.__setattr__(self, "quote_currency", quote_res.major_currency)
        object.__setattr__(self, "rate", r)
        if self.agreement_id is not None and not isinstance(self.agreement_id, AgreementId):
            object.__setattr__(self, "agreement_id", AgreementId(str(self.agreement_id)))
        if self.clause_reference is not None:
            object.__setattr__(self, "clause_reference", _text(self.clause_reference, "clause_reference"))

    @classmethod
    def quote_per_base(
        cls,
        *,
        quote_currency: CurrencyCode | str,
        base_currency: CurrencyCode | str,
        rate: Decimal | int | str,
        agreement_id: AgreementId | str | None = None,
        clause_reference: str | None = None,
        effective_date: date | None = None,
        description: str | None = None,
    ) -> ContractualFixedFXRate:
        """Explicit constructor for a rate quoted as `quote_currency` per 1 `base_currency` (e.g. USD per EUR)."""
        return cls(
            base_currency=CurrencyCode(str(base_currency)),
            quote_currency=CurrencyCode(str(quote_currency)),
            rate=_exact_decimal(rate, "rate"),
            agreement_id=AgreementId(str(agreement_id)) if agreement_id is not None else None,
            clause_reference=clause_reference,
            effective_date=effective_date,
            description=description,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class FXFixingRequirement:
    """Contractual FX fixing specification enforcing explicit conversion date, source, and anti-fallback rules."""

    source_currency: str
    target_currency: CurrencyCode
    conversion_date: date
    source_role: CurrencyRole = CurrencyRole.CONTRACT
    target_role: CurrencyRole = CurrencyRole.SETTLEMENT
    required_source: str | None = None
    required_tenor: str | None = None
    required_methodology: str | None = None
    triangulation_pivot: CurrencyCode | None = None
    allow_inverse: bool = True
    allow_triangulation: bool = False
    allow_date_mismatch: bool = False

    def __post_init__(self) -> None:
        src_res = resolve_currency_unit(self.source_currency)
        dst_res = resolve_currency_unit(self.target_currency)
        if dst_res.is_fractional:
            raise InvalidFXConversionError("FXFixingRequirement.target_currency must be a major ISO currency")
        if type(self.conversion_date) is not date:
            raise TypeError("FXFixingRequirement.conversion_date must be a datetime.date")
        sr = self.source_role if isinstance(self.source_role, CurrencyRole) else CurrencyRole(str(self.source_role))
        tr = self.target_role if isinstance(self.target_role, CurrencyRole) else CurrencyRole(str(self.target_role))
        pivot: CurrencyCode | None = None
        allow_tri = self.allow_triangulation
        if self.triangulation_pivot is not None:
            p_res = resolve_currency_unit(self.triangulation_pivot)
            if p_res.is_fractional:
                raise InvalidFXConversionError("triangulation_pivot must be a major ISO currency")
            pivot = p_res.major_currency
            allow_tri = True

        object.__setattr__(self, "source_currency", src_res.unit)
        object.__setattr__(self, "target_currency", dst_res.major_currency)
        object.__setattr__(self, "source_role", sr)
        object.__setattr__(self, "target_role", tr)
        object.__setattr__(self, "triangulation_pivot", pivot)
        object.__setattr__(self, "allow_triangulation", allow_tri)

    @property
    def source_major_currency(self) -> CurrencyCode:
        return resolve_currency_unit(self.source_currency).major_currency


@dataclass(frozen=True, slots=True, kw_only=True)
class TriangulationLeg:
    """One directed step in a direct, inverse, or triangulated FX conversion path."""

    from_currency: CurrencyCode
    to_currency: CurrencyCode
    fixing: FXFixing
    inverted: bool

    @property
    def pair_label(self) -> str:
        return f"{self.fixing.base}/{self.fixing.quote}"


@dataclass(frozen=True, slots=True, kw_only=True)
class FXConversionResult:
    """Complete auditable result of a monetary FX conversion (resolved or pending future fixing)."""

    resolved: bool
    original_money: Money
    source_currency: str
    target_currency: CurrencyCode
    source_role: CurrencyRole
    target_role: CurrencyRole
    conversion_date: date
    rate_basis: FXRateBasis | None = None
    effective_rate: Decimal | None = None
    unrounded_converted_amount: Decimal | None = None
    rounded_converted_amount: Decimal | None = None
    converted_money: Money | None = None
    applied_fixings: tuple[FXFixing, ...] = ()
    triangulation_legs: tuple[TriangulationLeg, ...] = ()
    contractual_fixed_rate: ContractualFixedFXRate | None = None
    rounding_audit: RoundingAuditRecord | None = None
    unresolved_reason: str | None = None


def _validate_fixing_matches_requirement(fixing: FXFixing, req: FXFixingRequirement) -> None:
    """Strictly validate fixing date, source, tenor, and methodology against contractual requirement."""
    fixing_utc_date = fixing.timestamp.astimezone(timezone.utc).date()
    if not req.allow_date_mismatch and fixing_utc_date != req.conversion_date:
        raise InvalidFXConversionError(
            f"FX fixing date ({fixing_utc_date.isoformat()}) for {fixing.base}/{fixing.quote} "
            f"does not match required contractual conversion_date ({req.conversion_date.isoformat()}); "
            "refusing to silently convert using a different or latest available exchange rate"
        )
    if req.required_source is not None and fixing.source != req.required_source:
        raise InvalidFXConversionError(
            f"FX fixing source ({fixing.source!r}) does not match required contractual source ({req.required_source!r})"
        )
    if req.required_tenor is not None and fixing.tenor != req.required_tenor:
        raise InvalidFXConversionError(
            f"FX fixing tenor ({fixing.tenor!r}) does not match required contractual tenor ({req.required_tenor!r})"
        )
    if req.required_methodology is not None and fixing.methodology != req.required_methodology:
        raise InvalidFXConversionError(
            f"FX fixing methodology ({fixing.methodology!r}) does not match required methodology ({req.required_methodology!r})"
        )


def _find_direct_or_inverse_leg(
    fixings: tuple[FXFixing, ...],
    from_ccy: CurrencyCode,
    to_ccy: CurrencyCode,
    *,
    allow_inverse: bool,
) -> TriangulationLeg | None:
    for f in fixings:
        if f.base == str(from_ccy) and f.quote == str(to_ccy):
            return TriangulationLeg(from_currency=from_ccy, to_currency=to_ccy, fixing=f, inverted=False)
    if allow_inverse:
        for f in fixings:
            if f.base == str(to_ccy) and f.quote == str(from_ccy):
                return TriangulationLeg(from_currency=from_ccy, to_currency=to_ccy, fixing=f, inverted=True)
    return None


def _apply_legs_exact(amount: Decimal, legs: tuple[TriangulationLeg, ...]) -> tuple[Decimal, Decimal]:
    """Multiply by direct rates before dividing by inverse rates to preserve maximum exact Decimal precision."""
    numerator = _ONE
    denominator = _ONE
    for leg in legs:
        if leg.inverted:
            denominator *= leg.fixing.rate
        else:
            numerator *= leg.fixing.rate
    converted = (amount * numerator) / denominator
    effective_rate = numerator / denominator
    return converted, effective_rate


def resolve_fx_conversion(
    amount: Money | Decimal | int | str,
    requirement: FXFixingRequirement,
    *,
    fx_fixing: FXFixing | None = None,
    fx_rate_set: FXRateSet | None = None,
    fixed_rate: ContractualFixedFXRate | None = None,
    rounding_schedule: RoundingSchedule | None = None,
) -> FXConversionResult:
    """Resolve an explicit FX conversion retaining original amount, fixing provenance, and unrounded value.

    - Never silently uses a rate from a different date or source when the contract specifies a fixing.
    - Returns `resolved=False` (without throwing) when no fixing has been published yet for a future fixing date.
    - Supports direct pairs (`base -> quote`), inverse pairs (`quote -> base`, e.g. `C_EUR = C_USD / X_USD_PER_EUR`),
      explicit pivot or graph triangulation over coherent `FXRateSet`, and contractually fixed FX rates.
    """
    if not isinstance(requirement, FXFixingRequirement):
        raise TypeError(f"Expected FXFixingRequirement, got {type(requirement).__name__}")

    if isinstance(amount, Money):
        orig_money = amount
        if orig_money.currency != requirement.source_currency:
            raise InvalidFXConversionError(
                f"Amount currency ({orig_money.currency}) does not match requirement source_currency ({requirement.source_currency})"
            )
    else:
        orig_money = Money(_exact_decimal(amount, "amount"), requirement.source_currency)

    major_money = orig_money.to_major()
    src_major = major_money.major_currency
    dst_major = requirement.target_currency

    def _finish(
        *,
        basis: FXRateBasis,
        unrounded: Decimal,
        eff_rate: Decimal,
        fixings: tuple[FXFixing, ...] = (),
        legs: tuple[TriangulationLeg, ...] = (),
        c_fixed: ContractualFixedFXRate | None = None,
    ) -> FXConversionResult:
        r_audit: RoundingAuditRecord | None = None
        if rounding_schedule is not None:
            r_audit = rounding_schedule.apply(
                RoundingLevel.FX_CONVERSION,
                unrounded,
                currency=dst_major,
                as_of=requirement.conversion_date,
            )
            rounded = r_audit.rounded_value
        else:
            rounded = unrounded
        return FXConversionResult(
            resolved=True,
            original_money=orig_money,
            source_currency=requirement.source_currency,
            target_currency=dst_major,
            source_role=requirement.source_role,
            target_role=requirement.target_role,
            conversion_date=requirement.conversion_date,
            rate_basis=basis,
            effective_rate=eff_rate,
            unrounded_converted_amount=unrounded,
            rounded_converted_amount=rounded,
            converted_money=Money(rounded, dst_major),
            applied_fixings=fixings,
            triangulation_legs=legs,
            contractual_fixed_rate=c_fixed,
            rounding_audit=r_audit,
        )

    # 1. Same major currency (handles fractional quotation -> major settlement, e.g. GBp -> GBP)
    if src_major == dst_major:
        return _finish(
            basis=FXRateBasis.SAME_CURRENCY,
            unrounded=major_money.amount,
            eff_rate=orig_money.scale_to_major,
        )

    supplied = sum(x is not None for x in (fx_fixing, fx_rate_set, fixed_rate))
    if supplied > 1:
        raise InvalidFXConversionError("Supply at most one of fx_fixing, fx_rate_set, or fixed_rate")

    # 2. Future / pending unresolved FX fixing
    if supplied == 0:
        return FXConversionResult(
            resolved=False,
            original_money=orig_money,
            source_currency=requirement.source_currency,
            target_currency=dst_major,
            source_role=requirement.source_role,
            target_role=requirement.target_role,
            conversion_date=requirement.conversion_date,
            unresolved_reason=(
                f"Pending FX fixing {src_major}->{dst_major} for conversion_date "
                f"{requirement.conversion_date.isoformat()}"
            ),
        )

    # 3. Contractually fixed FX rate
    if fixed_rate is not None:
        if not isinstance(fixed_rate, ContractualFixedFXRate):
            raise TypeError(f"Expected ContractualFixedFXRate, got {type(fixed_rate).__name__}")
        if fixed_rate.base_currency == src_major and fixed_rate.quote_currency == dst_major:
            unrounded = major_money.amount * fixed_rate.rate
            eff_rate = fixed_rate.rate
        elif (
            requirement.allow_inverse
            and fixed_rate.base_currency == dst_major
            and fixed_rate.quote_currency == src_major
        ):
            unrounded = major_money.amount / fixed_rate.rate
            eff_rate = _ONE / fixed_rate.rate
        else:
            raise InvalidFXConversionError(
                f"ContractualFixedFXRate ({fixed_rate.base_currency}/{fixed_rate.quote_currency}) "
                f"does not match {src_major} -> {dst_major}"
            )
        return _finish(
            basis=FXRateBasis.CONTRACTUALLY_FIXED,
            unrounded=unrounded,
            eff_rate=eff_rate,
            c_fixed=fixed_rate,
        )

    # 4. Single FXFixing (direct or inverse)
    if fx_fixing is not None:
        if not isinstance(fx_fixing, FXFixing):
            raise TypeError(f"Expected FXFixing, got {type(fx_fixing).__name__}")
        _validate_fixing_matches_requirement(fx_fixing, requirement)
        leg = _find_direct_or_inverse_leg(
            (fx_fixing,), src_major, dst_major, allow_inverse=requirement.allow_inverse
        )
        if leg is None:
            raise InvalidFXConversionError(
                f"FXFixing {fx_fixing.base}/{fx_fixing.quote} cannot convert {src_major} -> {dst_major} "
                f"(allow_inverse={requirement.allow_inverse})"
            )
        unrounded, eff_rate = _apply_legs_exact(major_money.amount, (leg,))
        basis = FXRateBasis.INVERSE if leg.inverted else FXRateBasis.DIRECT
        return _finish(
            basis=basis,
            unrounded=unrounded,
            eff_rate=eff_rate,
            fixings=(fx_fixing,),
            legs=(leg,),
        )

    # 5. Coherent FXRateSet (direct, inverse, or triangulated)
    assert fx_rate_set is not None
    if not isinstance(fx_rate_set, FXRateSet):
        raise TypeError(f"Expected FXRateSet, got {type(fx_rate_set).__name__}")
    for f in fx_rate_set.fixings:
        _validate_fixing_matches_requirement(f, requirement)

    # Check direct/inverse first unless an explicit triangulation pivot was mandated
    if requirement.triangulation_pivot is None:
        direct_leg = _find_direct_or_inverse_leg(
            fx_rate_set.fixings, src_major, dst_major, allow_inverse=requirement.allow_inverse
        )
        if direct_leg is not None:
            unrounded, eff_rate = _apply_legs_exact(major_money.amount, (direct_leg,))
            basis = FXRateBasis.INVERSE if direct_leg.inverted else FXRateBasis.DIRECT
            return _finish(
                basis=basis,
                unrounded=unrounded,
                eff_rate=eff_rate,
                fixings=(direct_leg.fixing,),
                legs=(direct_leg,),
            )

    if not requirement.allow_triangulation:
        raise InvalidFXConversionError(
            f"No direct/inverse fixing for {src_major}->{dst_major} in FXRateSet and triangulation is disabled"
        )

    # Explicit pivot triangulation
    if requirement.triangulation_pivot is not None:
        pivot = requirement.triangulation_pivot
        leg1 = _find_direct_or_inverse_leg(
            fx_rate_set.fixings, src_major, pivot, allow_inverse=requirement.allow_inverse
        )
        leg2 = _find_direct_or_inverse_leg(
            fx_rate_set.fixings, pivot, dst_major, allow_inverse=requirement.allow_inverse
        )
        if leg1 is None or leg2 is None:
            raise InvalidFXConversionError(
                f"Cannot triangulate {src_major} -> {pivot} -> {dst_major} from supplied FXRateSet"
            )
        legs = (leg1, leg2)
        unrounded, eff_rate = _apply_legs_exact(major_money.amount, legs)
        return _finish(
            basis=FXRateBasis.TRIANGULATED,
            unrounded=unrounded,
            eff_rate=eff_rate,
            fixings=(leg1.fixing, leg2.fixing),
            legs=legs,
        )

    # Shortest-path BFS triangulation over coherent FXRateSet
    adj: dict[CurrencyCode, list[TriangulationLeg]] = {}
    for f in fx_rate_set.fixings:
        b = CurrencyCode(f.base)
        q = CurrencyCode(f.quote)
        adj.setdefault(b, []).append(TriangulationLeg(from_currency=b, to_currency=q, fixing=f, inverted=False))
        if requirement.allow_inverse:
            adj.setdefault(q, []).append(TriangulationLeg(from_currency=q, to_currency=b, fixing=f, inverted=True))

    visited: set[CurrencyCode] = {src_major}
    queue: deque[tuple[CurrencyCode, tuple[TriangulationLeg, ...]]] = deque([(src_major, ())])
    while queue:
        curr_node, path = queue.popleft()
        for edge in adj.get(curr_node, ()):
            if edge.to_currency in visited:
                continue
            next_path = (*path, edge)
            if edge.to_currency == dst_major:
                unrounded, eff_rate = _apply_legs_exact(major_money.amount, next_path)
                return _finish(
                    basis=FXRateBasis.TRIANGULATED,
                    unrounded=unrounded,
                    eff_rate=eff_rate,
                    fixings=tuple(leg.fixing for leg in next_path),
                    legs=next_path,
                )
            visited.add(edge.to_currency)
            queue.append((edge.to_currency, next_path))

    raise InvalidFXConversionError(f"FXRateSet contains no conversion path from {src_major} to {dst_major}")


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowFXConversionOutcome:
    """Result of converting a :class:`CashFlow` to a target currency with full FX audit trail."""

    conversion: FXConversionResult
    cashflow: CashFlow


def convert_cashflow_currency(
    cashflow: CashFlow,
    requirement: FXFixingRequirement,
    *,
    new_cashflow_id: CashFlowId | str | None = None,
    fx_fixing: FXFixing | None = None,
    fx_rate_set: FXRateSet | None = None,
    fixed_rate: ContractualFixedFXRate | None = None,
    rounding_schedule: RoundingSchedule | None = None,
    precision_policy: AmountPrecisionPolicy | None = None,
    provenance: AmountProvenance | None = None,
) -> CashFlowFXConversionOutcome:
    """Convert an existing :class:`CashFlow` to `requirement.target_currency` preserving original amount and FX provenance."""
    if not isinstance(cashflow, CashFlow):
        raise TypeError(f"Expected CashFlow, got {type(cashflow).__name__}")
    if not isinstance(requirement, FXFixingRequirement):
        raise TypeError(f"Expected FXFixingRequirement, got {type(requirement).__name__}")

    target_ccy = requirement.target_currency
    cf_id = new_cashflow_id if new_cashflow_id is not None else cashflow.cashflow_id
    pp = precision_policy if precision_policy is not None else cashflow.amount.precision_policy
    prov = provenance if provenance is not None else cashflow.amount.provenance

    # Propagate unresolved source amount without inventing zero
    if not cashflow.amount.has_value or cashflow.amount.value is None:
        unresolved_conv = FXConversionResult(
            resolved=False,
            original_money=Money(_ZERO, cashflow.currency),
            source_currency=str(cashflow.currency),
            target_currency=target_ccy,
            source_role=requirement.source_role,
            target_role=requirement.target_role,
            conversion_date=requirement.conversion_date,
            unresolved_reason="Underlying cashflow amount is unresolved",
        )
        new_attrs = {
            **dict(cashflow.metadata.attributes),
            "original_currency": str(cashflow.currency),
            "fx_conversion_date": requirement.conversion_date.isoformat(),
            "fx_source_role": requirement.source_role.value,
            "fx_target_role": requirement.target_role.value,
        }
        out_cf = replace(
            cashflow,
            cashflow_id=cf_id if isinstance(cf_id, CashFlowId) else CashFlowId(str(cf_id)),
            currency=target_ccy,
            status=CashFlowStatus.UNRESOLVED,
            amount=UnresolvedAmount(
                currency=target_ccy,
                outstanding_inputs=(
                    *cashflow.amount.outstanding_inputs,
                    f"fx_fixing:{cashflow.currency}->{target_ccy}@{requirement.conversion_date.isoformat()}",
                ),
                unresolved_reason="Underlying cashflow amount is unresolved for FX conversion",
                precision_policy=pp,
                provenance=prov,
            ),
            metadata=replace(cashflow.metadata, attributes=new_attrs),
        )
        return CashFlowFXConversionOutcome(conversion=unresolved_conv, cashflow=out_cf)

    conv = resolve_fx_conversion(
        Money(cashflow.amount.value, cashflow.currency),
        requirement,
        fx_fixing=fx_fixing,
        fx_rate_set=fx_rate_set,
        fixed_rate=fixed_rate,
        rounding_schedule=rounding_schedule,
    )

    attrs: dict[str, object] = {
        **dict(cashflow.metadata.attributes),
        "original_amount": str(cashflow.amount.value),
        "original_currency": str(cashflow.currency),
        "fx_conversion_date": requirement.conversion_date.isoformat(),
        "fx_source_role": requirement.source_role.value,
        "fx_target_role": requirement.target_role.value,
    }

    if not conv.resolved or conv.rounded_converted_amount is None:
        if requirement.required_source is not None:
            attrs["fx_required_source"] = requirement.required_source
        out_cf = replace(
            cashflow,
            cashflow_id=cf_id if isinstance(cf_id, CashFlowId) else CashFlowId(str(cf_id)),
            currency=target_ccy,
            status=CashFlowStatus.UNRESOLVED,
            amount=UnresolvedAmount(
                currency=target_ccy,
                outstanding_inputs=(
                    f"fx_fixing:{requirement.source_major_currency}->{target_ccy}@{requirement.conversion_date.isoformat()}",
                ),
                unresolved_reason=conv.unresolved_reason or "Pending contractual FX fixing",
                precision_policy=pp,
                provenance=prov,
            ),
            metadata=replace(cashflow.metadata, attributes=attrs),
        )
        return CashFlowFXConversionOutcome(conversion=conv, cashflow=out_cf)

    assert conv.rate_basis is not None and conv.effective_rate is not None and conv.unrounded_converted_amount is not None
    attrs["fx_rate_basis"] = conv.rate_basis.value
    attrs["fx_effective_rate"] = str(conv.effective_rate)
    attrs["fx_unrounded_converted_amount"] = str(conv.unrounded_converted_amount)
    if conv.applied_fixings:
        attrs["fx_sources"] = tuple(f.source for f in conv.applied_fixings)
        attrs["fx_fixing_timestamps"] = tuple(f.timestamp.isoformat() for f in conv.applied_fixings)
        attrs["fx_fixing_pairs"] = tuple(f"{f.base}/{f.quote}={f.rate}" for f in conv.applied_fixings)
    if conv.contractual_fixed_rate is not None:
        attrs["fx_contractual_fixed_pair"] = (
            f"{conv.contractual_fixed_rate.base_currency}/{conv.contractual_fixed_rate.quote_currency}"
            f"={conv.contractual_fixed_rate.rate}"
        )
    if conv.rounding_audit is not None:
        attrs["fx_rounding_difference"] = str(conv.rounding_audit.rounding_difference)

    converted_val = conv.rounded_converted_amount
    new_amount: AnyCashFlowAmount = (
        ZeroAmount(currency=target_ccy, precision_policy=pp, provenance=prov)
        if converted_val == _ZERO
        else KnownAmount(value=converted_val, currency=target_ccy, precision_policy=pp, provenance=prov)
    )
    out_cf = replace(
        cashflow,
        cashflow_id=cf_id if isinstance(cf_id, CashFlowId) else CashFlowId(str(cf_id)),
        currency=target_ccy,
        amount=new_amount,
        metadata=replace(cashflow.metadata, attributes=attrs),
    )
    return CashFlowFXConversionOutcome(conversion=conv, cashflow=out_cf)
