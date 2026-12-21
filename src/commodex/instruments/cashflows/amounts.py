"""Certainty-aware monetary amount hierarchy for Commodex cashflows.

Distinguishes explicitly between definitive, zero, estimated, projected, partial, formula,
conditional, scenario, and unresolved amounts so that missing fixings or unresolved conditions
can never be silently interpreted as a zero-value cashflow.
"""

from __future__ import annotations

from . import exceptions as errors

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any, TypeAlias

from ...core.calendar.types import UTCTimestamp
from ...core.conventions.enums import RoundingMode
from ..specifications.identifiers import _text
from .enums import AmountCertainty, CashFlowDirection
from .identifiers import CurrencyCode
from .money import Money, _exact_decimal
from .references import PayoffReference

__all__ = (
    "AmountPrecisionPolicy",
    "AmountAssumption",
    "AmountProvenance",
    "CashFlowAmount",
    "KnownAmount",
    "ZeroAmount",
    "EstimatedAmount",
    "ProjectedAmount",
    "PartialAmount",
    "FormulaAmount",
    "ConditionalAmount",
    "ScenarioAmount",
    "UnresolvedAmount",
    "AnyCashFlowAmount",
    "require_definitive_amount",
)

_ALLOWS_NONE_VALUE = frozenset(
    {
        AmountCertainty.PARTIAL,
        AmountCertainty.FORMULA,
        AmountCertainty.CONDITIONAL,
        AmountCertainty.CONTINGENT,
        AmountCertainty.UNRESOLVED,
    }
)

_RESOLVED_CERTAINTIES = frozenset(
    {
        AmountCertainty.KNOWN,
        AmountCertainty.ZERO,
        AmountCertainty.PROVISIONAL,
    }
)

_DEFINITIVE_CERTAINTIES = frozenset(
    {
        AmountCertainty.KNOWN,
        AmountCertainty.ZERO,
    }
)


def _freeze_any_mapping(raw: Mapping[str, Any] | None, name: str) -> Mapping[str, Any]:
    if not raw:
        return MappingProxyType({})
    if not isinstance(raw, Mapping):
        raise TypeError(f"{name} must be a Mapping")
    return MappingProxyType({str(k): v for k, v in sorted(raw.items(), key=lambda kv: str(kv[0]))})


def _freeze_str_mapping(raw: Mapping[str, str] | None, name: str) -> Mapping[str, str]:
    if not raw:
        return MappingProxyType({})
    if not isinstance(raw, Mapping):
        raise TypeError(f"{name} must be a Mapping[str, str]")
    return MappingProxyType(
        {_text(str(k), f"{name} key"): _text(str(v), f"{name}[{k!r}]") for k, v in sorted(raw.items(), key=lambda kv: str(kv[0]))}
    )


def _clean_str_tuple(raw: tuple[str, ...] | list[str], name: str) -> tuple[str, ...]:
    if isinstance(raw, (str, bytes)):
        raise TypeError(f"{name} must be a sequence of strings, not a single str")
    return tuple(_text(str(item), f"{name} item") for item in raw)


def _opt_utc(val: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, UTCTimestamp):
        return val.value
    if isinstance(val, datetime):
        return UTCTimestamp(val).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_date(val: date | None, name: str) -> date | None:
    if val is None:
        return None
    if type(val) is not date:
        raise TypeError(f"{name} must be a datetime.date (got {type(val).__name__})")
    return val


@dataclass(frozen=True, slots=True, kw_only=True)
class AmountPrecisionPolicy:
    """Precision and rounding rules governing monetary cashflow amount calculation."""

    decimal_places: int | None = None
    rounding_mode: RoundingMode = RoundingMode.HALF_UP
    working_precision: int = 28
    round_final_only: bool = True

    def __post_init__(self) -> None:
        if self.decimal_places is not None:
            if isinstance(self.decimal_places, bool) or not isinstance(self.decimal_places, int) or self.decimal_places < 0:
                raise errors.InvalidCashFlowAmountError(f"decimal_places must be an int >= 0 or None (got {self.decimal_places!r})")
        rm = (
            self.rounding_mode
            if isinstance(self.rounding_mode, RoundingMode)
            else RoundingMode(str(self.rounding_mode))
        )
        if isinstance(self.working_precision, bool) or not isinstance(self.working_precision, int) or self.working_precision < 6:
            raise errors.InvalidCashFlowAmountError(f"working_precision must be an int >= 6 (got {self.working_precision!r})")
        if not isinstance(self.round_final_only, bool):
            raise TypeError("round_final_only must be a bool")
        object.__setattr__(self, "rounding_mode", rm)

    def apply(self, amount: Decimal) -> Decimal:
        """Apply contractual rounding if ``decimal_places`` is configured."""
        dec = _exact_decimal(amount, "amount")
        if self.decimal_places is None:
            return dec
        quant = Decimal(10) ** (-self.decimal_places)
        return dec.quantize(quant, rounding=self.rounding_mode.decimal_rounding)


@dataclass(frozen=True, slots=True, kw_only=True)
class AmountAssumption:
    """Explicitly declared assumption used in an estimated, projected, or scenario amount."""

    name: str
    value: Any
    description: str | None = None
    source: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "AmountAssumption.name"))
        if self.description is not None:
            object.__setattr__(self, "description", _text(self.description, "AmountAssumption.description"))
        if self.source is not None:
            object.__setattr__(self, "source", _text(self.source, "AmountAssumption.source"))


@dataclass(frozen=True, slots=True, kw_only=True)
class AmountProvenance:
    """Audit provenance describing how and when an amount was derived or supplied."""

    source: str | None = None
    methodology: str | None = None
    calculated_at: datetime | None = None
    provider_id: str | None = None
    input_references: tuple[str, ...] = ()
    notes: str | None = None

    def __post_init__(self) -> None:
        if self.source is not None:
            object.__setattr__(self, "source", _text(self.source, "AmountProvenance.source"))
        if self.methodology is not None:
            object.__setattr__(self, "methodology", _text(self.methodology, "AmountProvenance.methodology"))
        object.__setattr__(self, "calculated_at", _opt_utc(self.calculated_at, "AmountProvenance.calculated_at"))
        if self.provider_id is not None:
            object.__setattr__(self, "provider_id", _text(self.provider_id, "AmountProvenance.provider_id"))
        object.__setattr__(self, "input_references", _clean_str_tuple(self.input_references, "input_references"))
        if self.notes is not None:
            object.__setattr__(self, "notes", _text(self.notes, "AmountProvenance.notes"))


@dataclass(frozen=True, kw_only=True)
class CashFlowAmount:
    """Base currency-tagged monetary amount preserving certainty, inputs, assumptions, and provenance.

    Invariants:
    - ``value`` represents a non-negative monetary magnitude (directional sign lives on ``CashFlow.direction``).
    - ``value=None`` is permitted only when ``certainty`` represents an incomplete/unresolved amount
      (``PARTIAL``, ``FORMULA``, ``CONDITIONAL``, ``CONTINGENT``, or ``UNRESOLVED``).
    - Missing inputs or unresolved conditions are NEVER silently converted into zero.
    """

    value: Decimal | None = None
    currency: CurrencyCode
    certainty: AmountCertainty = AmountCertainty.KNOWN
    formula: str | None = None
    payoff_reference: PayoffReference | None = None
    known_inputs: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    outstanding_inputs: tuple[str, ...] = ()
    assumptions: tuple[AmountAssumption, ...] = ()
    observation_versions: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    precision_policy: AmountPrecisionPolicy | None = None
    provenance: AmountProvenance | None = None
    gross_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    fee_amount: Decimal | None = None
    unresolved_reason: str | None = None

    def __post_init__(self) -> None:
        ccy = self.currency if isinstance(self.currency, CurrencyCode) else CurrencyCode(str(self.currency))
        cert = self.certainty if isinstance(self.certainty, AmountCertainty) else AmountCertainty(str(self.certainty))
        object.__setattr__(self, "currency", ccy)
        object.__setattr__(self, "certainty", cert)

        if self.value is None:
            if cert not in _ALLOWS_NONE_VALUE:
                raise errors.InvalidCashFlowAmountError(
                    f"CashFlowAmount.value cannot be None when certainty={cert.value!r}; "
                    "use an unresolved, partial, formula, conditional, or contingent amount type"
                )
        else:
            val = _exact_decimal(self.value, "CashFlowAmount.value")
            if val < Decimal("0"):
                raise errors.InvalidCashFlowAmountError(
                    f"CashFlowAmount.value must be a non-negative magnitude (got {val}); "
                    "express outflow via CashFlowDirection.PAY"
                )
            object.__setattr__(self, "value", val)

        if self.formula is not None:
            object.__setattr__(self, "formula", _text(self.formula, "formula"))
        if self.payoff_reference is not None and not isinstance(self.payoff_reference, PayoffReference):
            raise TypeError("payoff_reference must be a PayoffReference or None")

        object.__setattr__(self, "known_inputs", _freeze_any_mapping(self.known_inputs, "known_inputs"))
        object.__setattr__(self, "outstanding_inputs", _clean_str_tuple(self.outstanding_inputs, "outstanding_inputs"))

        assumptions_tuple = tuple(self.assumptions)
        for item in assumptions_tuple:
            if not isinstance(item, AmountAssumption):
                raise TypeError("assumptions must contain AmountAssumption instances")
        object.__setattr__(self, "assumptions", assumptions_tuple)

        object.__setattr__(
            self, "observation_versions", _freeze_str_mapping(self.observation_versions, "observation_versions")
        )
        if self.precision_policy is not None and not isinstance(self.precision_policy, AmountPrecisionPolicy):
            raise TypeError("precision_policy must be an AmountPrecisionPolicy or None")
        if self.provenance is not None and not isinstance(self.provenance, AmountProvenance):
            raise TypeError("provenance must be an AmountProvenance or None")

        for attr in ("gross_amount", "tax_amount", "fee_amount"):
            raw = getattr(self, attr)
            if raw is not None:
                object.__setattr__(self, attr, _exact_decimal(raw, f"CashFlowAmount.{attr}"))
        if self.unresolved_reason is not None:
            object.__setattr__(self, "unresolved_reason", _text(self.unresolved_reason, "unresolved_reason"))

    @classmethod
    def known(
        cls,
        amount: Decimal | int | str,
        currency: CurrencyCode | str,
        **kwargs: Any,
    ) -> KnownAmount:
        """Convenience constructor for a definitively determined :class:`KnownAmount`."""
        return KnownAmount(
            value=_exact_decimal(amount, "amount"),
            currency=CurrencyCode(str(currency)),
            **kwargs,
        )

    @classmethod
    def zero(
        cls,
        currency: CurrencyCode | str,
        *,
        reason: str | None = None,
        **kwargs: Any,
    ) -> ZeroAmount:
        """Convenience constructor for an explicitly determined :class:`ZeroAmount`."""
        return ZeroAmount(
            currency=CurrencyCode(str(currency)),
            reason=reason,
            **kwargs,
        )

    @classmethod
    def unresolved(
        cls,
        currency: CurrencyCode | str,
        *,
        reason: str = "pending_fixing",
        outstanding_inputs: tuple[str, ...] = (),
        **kwargs: Any,
    ) -> UnresolvedAmount:
        """Convenience constructor for an :class:`UnresolvedAmount` (never coerced to zero)."""
        return UnresolvedAmount(
            currency=CurrencyCode(str(currency)),
            unresolved_reason=reason,
            outstanding_inputs=outstanding_inputs,
            **kwargs,
        )

    @property
    def has_value(self) -> bool:
        """Whether a numeric monetary magnitude is attached (may still be estimated/projected/scenario)."""
        return self.value is not None

    @property
    def is_resolved(self) -> bool:
        """Whether the amount is contractually resolved (known, explicitly zero, or provisional)."""
        return self.value is not None and self.certainty in _RESOLVED_CERTAINTIES

    @property
    def is_definitive(self) -> bool:
        """Whether the amount is definitively determined (``KnownAmount`` or ``ZeroAmount``)."""
        return self.value is not None and self.certainty in _DEFINITIVE_CERTAINTIES and not self.outstanding_inputs

    @property
    def is_zero(self) -> bool:
        """True ONLY when explicitly resolved to zero; never True for unresolved/partial/formula amounts."""
        return self.is_resolved and self.value == Decimal("0")

    @property
    def rounded_value(self) -> Decimal | None:
        """Return ``value`` rounded via ``precision_policy`` when both are present."""
        if self.value is None:
            return None
        if self.precision_policy is None:
            return self.value
        return self.precision_policy.apply(self.value)

    def to_money(self, direction: CashFlowDirection = CashFlowDirection.RECEIVE) -> Money | None:
        """Convert available numeric magnitude to signed :class:`Money`, or ``None`` if unavailable."""
        if self.value is None:
            return None
        return Money(self.value * direction.sign, self.currency)


@dataclass(frozen=True, kw_only=True)
class KnownAmount(CashFlowAmount):
    """Definitively determined contractual monetary amount with no outstanding inputs."""

    value: Decimal
    certainty: AmountCertainty = field(default=AmountCertainty.KNOWN, init=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.outstanding_inputs:
            raise errors.InvalidCashFlowAmountError(
                f"KnownAmount cannot have outstanding_inputs ({self.outstanding_inputs!r}); "
                "use PartialAmount, EstimatedAmount, or UnresolvedAmount instead"
            )


@dataclass(frozen=True, kw_only=True)
class ZeroAmount(CashFlowAmount):
    """Explicitly determined contractual zero payment (distinct from unresolved or missing data)."""

    value: Decimal = Decimal("0")
    certainty: AmountCertainty = field(default=AmountCertainty.ZERO, init=False)
    reason: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.value != Decimal("0"):
            raise errors.InvalidCashFlowAmountError(f"ZeroAmount.value must equal Decimal('0') (got {self.value})")
        if self.outstanding_inputs:
            raise errors.InvalidCashFlowAmountError(
                f"ZeroAmount cannot have outstanding_inputs ({self.outstanding_inputs!r}); "
                "a missing fixing must never be represented as ZeroAmount"
            )
        if self.reason is not None:
            object.__setattr__(self, "reason", _text(self.reason, "ZeroAmount.reason"))


@dataclass(frozen=True, kw_only=True)
class EstimatedAmount(CashFlowAmount):
    """Monetary amount calculated using explicitly declared assumptions."""

    value: Decimal
    certainty: AmountCertainty = field(default=AmountCertainty.ESTIMATED, init=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        if not self.assumptions:
            raise errors.InvalidCashFlowAmountError("EstimatedAmount requires at least one declared AmountAssumption")


@dataclass(frozen=True, kw_only=True)
class ProjectedAmount(CashFlowAmount):
    """Future monetary amount conditional on supplied inputs (e.g. forward prices or supplied forecasts)."""

    value: Decimal
    certainty: AmountCertainty = field(default=AmountCertainty.PROJECTED, init=False)
    projection_date: date | None = None
    projection_basis: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "projection_date", _opt_date(self.projection_date, "projection_date"))
        if self.projection_basis is not None:
            object.__setattr__(self, "projection_basis", _text(self.projection_basis, "projection_basis"))


@dataclass(frozen=True, kw_only=True)
class PartialAmount(CashFlowAmount):
    """Amount with known realised components and remaining unresolved components or inputs.

    ``value`` remains ``None`` so the known subtotal is never mistaken for the complete payment;
    callers inspect ``known_value`` and ``known_money()`` explicitly.
    """

    known_value: Decimal
    value: Decimal | None = field(default=None, init=False)
    certainty: AmountCertainty = field(default=AmountCertainty.PARTIAL, init=False)
    resolved_component_ids: tuple[str, ...] = ()
    unresolved_component_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        super().__post_init__()
        kv = _exact_decimal(self.known_value, "PartialAmount.known_value")
        if kv < Decimal("0"):
            raise errors.InvalidCashFlowAmountError(f"PartialAmount.known_value must be >= 0 (got {kv})")
        object.__setattr__(self, "known_value", kv)
        r_ids = _clean_str_tuple(self.resolved_component_ids, "resolved_component_ids")
        u_ids = _clean_str_tuple(self.unresolved_component_ids, "unresolved_component_ids")
        object.__setattr__(self, "resolved_component_ids", r_ids)
        object.__setattr__(self, "unresolved_component_ids", u_ids)
        if not u_ids and not self.outstanding_inputs:
            raise errors.InvalidCashFlowAmountError(
                "PartialAmount requires at least one unresolved_component_id or outstanding_input"
            )

    def known_money(self, direction: CashFlowDirection = CashFlowDirection.RECEIVE) -> Money:
        """Signed :class:`Money` representing ONLY the known portion realised so far."""
        return Money(self.known_value * direction.sign, self.currency)


@dataclass(frozen=True, kw_only=True)
class FormulaAmount(CashFlowAmount):
    """Contractual calculation expression or payoff reference awaiting evaluation."""

    value: Decimal | None = field(default=None, init=False)
    certainty: AmountCertainty = field(default=AmountCertainty.FORMULA, init=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.formula is None and self.payoff_reference is None:
            raise errors.InvalidCashFlowAmountError("FormulaAmount requires either formula or payoff_reference")


@dataclass(frozen=True, kw_only=True)
class ConditionalAmount(CashFlowAmount):
    """Amount dependent on an unresolved contractual condition (e.g. barrier, trigger, event)."""

    condition_expression: str
    if_true_amount: CashFlowAmount | None = None
    if_false_amount: CashFlowAmount | None = None
    value: Decimal | None = field(default=None, init=False)
    certainty: AmountCertainty = field(default=AmountCertainty.CONDITIONAL, init=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "condition_expression", _text(self.condition_expression, "condition_expression"))
        for branch_name, branch in (
            ("if_true_amount", self.if_true_amount),
            ("if_false_amount", self.if_false_amount),
        ):
            if branch is not None:
                if not isinstance(branch, CashFlowAmount):
                    raise TypeError(f"{branch_name} must be a CashFlowAmount or None")
                if branch.currency != self.currency:
                    raise errors.InvalidCashFlowAmountError(
                        f"ConditionalAmount.{branch_name} currency ({branch.currency}) "
                        f"does not match ({self.currency})"
                    )


@dataclass(frozen=True, kw_only=True)
class ScenarioAmount(CashFlowAmount):
    """Amount calculated under a specific named hypothetical scenario."""

    scenario_id: str
    scenario_name: str | None = None
    value: Decimal
    certainty: AmountCertainty = field(default=AmountCertainty.SCENARIO, init=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "scenario_id", _text(self.scenario_id, "scenario_id"))
        if self.scenario_name is not None:
            object.__setattr__(self, "scenario_name", _text(self.scenario_name, "scenario_name"))


@dataclass(frozen=True, kw_only=True)
class UnresolvedAmount(CashFlowAmount):
    """Insufficient information to determine an amount (never silently coerced to zero)."""

    value: Decimal | None = field(default=None, init=False)
    certainty: AmountCertainty = field(default=AmountCertainty.UNRESOLVED, init=False)
    unresolved_reason: str = "insufficient_information"

    def __post_init__(self) -> None:
        super().__post_init__()
        if not self.unresolved_reason:
            raise errors.InvalidCashFlowAmountError("UnresolvedAmount requires a non-empty unresolved_reason")


AnyCashFlowAmount: TypeAlias = (
    KnownAmount
    | ZeroAmount
    | EstimatedAmount
    | ProjectedAmount
    | PartialAmount
    | FormulaAmount
    | ConditionalAmount
    | ScenarioAmount
    | UnresolvedAmount
    | CashFlowAmount
)


def require_definitive_amount(amount: CashFlowAmount) -> Decimal:
    """Return the exact definitive monetary magnitude or raise ``ValueError`` if not definitive."""
    if not isinstance(amount, CashFlowAmount):
        raise TypeError(f"Expected CashFlowAmount, got {type(amount).__name__}")
    if not amount.is_definitive or amount.value is None:
        raise errors.UnresolvedCashFlowError(
            f"Amount is not definitively determined (type={type(amount).__name__}, "
            f"certainty={amount.certainty.value!r}, outstanding_inputs={amount.outstanding_inputs!r})"
        )
    return amount.value
