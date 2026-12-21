"""Exact monetary value objects, currency baskets, and explicit FX conversion built on ``core.units``.

Reuses :data:`commodex.core.units.currencies.CURRENCY_CATALOG`,
:func:`commodex.core.units.currencies.resolve_currency`,
:func:`commodex.core.units.currencies.round_currency`,
:class:`commodex.core.units.currencies.CurrencySettlementRule`,
:class:`commodex.core.units.currencies.FXFixing`,
:class:`commodex.core.units.currencies.FXRateSet`, and
:data:`commodex.core.units.registry.ureg` rather than introducing a duplicate currency registry.
"""

from __future__ import annotations

from . import exceptions as errors

from collections import deque
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

import pint

from ...core.conventions.enums import RoundingMode
from ...core.units.conversions import _numerator_currency_iso
from ...core.units.currencies import (
    CURRENCY_CATALOG,
    CurrencyCatalog,
    CurrencyDefinition,
    CurrencySettlementRule,
    FXFixing,
    FXRateSet,
    resolve_currency,
    round_currency,
)
from ...core.units.registry import ureg
from ..specifications.identifiers import _text
from .identifiers import CurrencyCode

__all__ = (
    "MoneyPrecisionBasis",
    "CurrencyConversion",
    "Money",
    "MoneyBasket",
    "CurrencyBasket",
    "CurrencyDefinition",
    "CurrencySettlementRule",
    "FXFixing",
    "FXRateSet",
    "resolve_currency_unit",
    "convert_money",
    "sum_money",
)


def _exact_decimal(value: Decimal | int | str, name: str = "amount") -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise errors.InvalidCashFlowAmountError(f"{name} must be finite (got {dec})")
    return dec


class MoneyPrecisionBasis(StrEnum):
    """Distinguishes unrounded exact amounts from cash, accounting, and contractual rounding."""

    EXACT = "exact"
    CASH = "cash"
    ACCOUNTING = "accounting"
    CONTRACTUAL = "contractual"


@dataclass(frozen=True, slots=True)
class _ResolvedCurrencyUnit:
    unit: str
    major_currency: CurrencyCode
    definition: CurrencyDefinition
    scale_to_major: Decimal
    is_fractional: bool


def resolve_currency_unit(
    token: str | CurrencyCode,
    *,
    as_of: date | str | None = None,
    catalog: CurrencyCatalog = CURRENCY_CATALOG,
) -> _ResolvedCurrencyUnit:
    """Resolve a major ISO currency code (e.g. ``USD``, ``JPY``) or fractional unit (e.g. ``GBp``, ``USD_cent``)
    strictly through ``commodex.core.units``.
    """
    raw = _text(str(token), "currency")

    # 1. Case-sensitive check against core ureg (handles major codes AND fractional units like 'GBp', 'USD_cent', 'pence')
    candidate = raw
    if candidate not in ureg:
        if raw.islower() or raw.isupper():
            upper = raw.upper()
            if upper in ureg:
                candidate = upper
            else:
                raise ValueError(f"Unknown currency or fractional currency unit: {raw!r}")
        else:
            raise ValueError(
                f"Unknown or ambiguous mixed-case currency unit: {raw!r}; "
                "use a registered ISO code (e.g. 'GBP') or registered fractional unit (e.g. 'GBp')"
            )

    dim = ureg.get_dimensionality(candidate)
    if len(dim) != 1:
        raise ValueError(f"Unit {raw!r} is not a pure currency denomination (dimensionality={dim})")
    dim_key, dim_exp = next(iter(dim.items()))
    if not str(dim_key).startswith("[currency_") or dim_exp != 1:
        raise ValueError(f"Unit {raw!r} is not a pure currency denomination (dimensionality={dim})")

    one_unit = ureg.Quantity(Decimal("1"), candidate)
    major_iso = _numerator_currency_iso(one_unit)
    definition = (
        catalog.resolve(major_iso, as_of=as_of, allow_historical=as_of is None)
        if catalog is not CURRENCY_CATALOG
        else resolve_currency(major_iso, as_of=as_of, allow_historical=as_of is None)
    )
    if definition.category in {"testing", "no_currency"}:
        raise ValueError(f"Currency {major_iso!r} ({definition.category}) cannot represent monetary amounts")

    major_code = CurrencyCode(major_iso)
    is_fractional = candidate != major_iso
    if is_fractional:
        scale = _exact_decimal(one_unit.to(major_iso).magnitude, "scale_to_major")
        canonical_unit: str = candidate
    else:
        scale = Decimal("1")
        canonical_unit = major_code

    return _ResolvedCurrencyUnit(
        unit=canonical_unit,
        major_currency=major_code,
        definition=definition,
        scale_to_major=scale,
        is_fractional=is_fractional,
    )


def _rate_from_rate_set(fx_rate_set: FXRateSet, source_major: str, target_major: str) -> Decimal:
    """Resolve an exact conversion factor (``1 source_major = factor target_major``) from a coherent ``FXRateSet``."""
    if source_major == target_major:
        return Decimal("1")
    direct = f"{source_major}/{target_major}"
    if direct in fx_rate_set:
        return fx_rate_set[direct]
    inverse = f"{target_major}/{source_major}"
    if inverse in fx_rate_set:
        return Decimal("1") / fx_rate_set[inverse]

    graph: dict[str, list[tuple[str, Decimal]]] = {}
    for fixing in fx_rate_set.fixings:
        graph.setdefault(fixing.base, []).append((fixing.quote, fixing.rate))
        graph.setdefault(fixing.quote, []).append((fixing.base, Decimal("1") / fixing.rate))

    if source_major not in graph or target_major not in graph:
        raise errors.InvalidFXConversionError(f"FXRateSet does not contain a conversion path from {source_major} to {target_major}")

    visited: set[str] = {source_major}
    queue: deque[tuple[str, Decimal]] = deque([(source_major, Decimal("1"))])
    while queue:
        node, acc_rate = queue.popleft()
        for nxt, edge_rate in graph.get(node, ()):
            if nxt in visited:
                continue
            next_rate = acc_rate * edge_rate
            if nxt == target_major:
                return next_rate
            visited.add(nxt)
            queue.append((nxt, next_rate))

    raise errors.InvalidFXConversionError(f"FXRateSet does not contain a conversion path from {source_major} to {target_major}")


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencyConversion:
    """Explicit currency conversion specification (``1 source_currency = rate target_currency``)."""

    source_currency: CurrencyCode
    target_currency: CurrencyCode
    rate: Decimal
    source_reference: str | None = None

    def __post_init__(self) -> None:
        src = resolve_currency_unit(self.source_currency)
        dst = resolve_currency_unit(self.target_currency)
        if src.is_fractional or dst.is_fractional:
            raise errors.InvalidFXConversionError("CurrencyConversion must be specified between major ISO currencies")
        r = _exact_decimal(self.rate, "CurrencyConversion.rate")
        if r <= Decimal("0"):
            raise errors.InvalidFXConversionError(f"CurrencyConversion.rate must be positive (got {r})")
        if src.major_currency == dst.major_currency and r != Decimal("1"):
            raise errors.InvalidFXConversionError("Same-currency CurrencyConversion must have rate == 1")
        object.__setattr__(self, "source_currency", src.major_currency)
        object.__setattr__(self, "target_currency", dst.major_currency)
        object.__setattr__(self, "rate", r)
        if self.source_reference is not None:
            object.__setattr__(self, "source_reference", _text(self.source_reference, "source_reference"))

    @classmethod
    def from_fx_fixing(cls, fixing: FXFixing) -> CurrencyConversion:
        if not isinstance(fixing, FXFixing):
            raise TypeError(f"Expected FXFixing, got {type(fixing).__name__}")
        return cls(
            source_currency=CurrencyCode(fixing.base),
            target_currency=CurrencyCode(fixing.quote),
            rate=fixing.rate,
            source_reference=f"{fixing.source}:{fixing.tenor}:{fixing.methodology}",
        )

    def inverted(self) -> CurrencyConversion:
        return CurrencyConversion(
            source_currency=self.target_currency,
            target_currency=self.source_currency,
            rate=Decimal("1") / self.rate,
            source_reference=self.source_reference,
        )


@dataclass(frozen=True)
class Money:
    """Immutable exact monetary value backed by ``commodex.core.units`` currencies and fractional units.

    - Supports major ISO currencies (``USD``, ``EUR``, ``JPY``, ``KWD``, ``GBP``) and registered
      fractional currency quotations (``GBp``, ``USD_cent``, ``EUR_cent``, ``pence``, ``cent``).
    - Supports negative economic values (outflows, payables, negative prices).
    - Rejects implicit cross-currency arithmetic and cross-currency ordering; explicit conversion
      via :meth:`convert` (or :func:`convert_money`) is required.
    """

    amount: Decimal
    currency: str
    precision_basis: MoneyPrecisionBasis = field(default=MoneyPrecisionBasis.EXACT, compare=False, hash=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "Money.amount"))
        resolved = resolve_currency_unit(self.currency)
        object.__setattr__(self, "currency", resolved.unit)
        pb = (
            self.precision_basis
            if isinstance(self.precision_basis, MoneyPrecisionBasis)
            else MoneyPrecisionBasis(str(self.precision_basis))
        )
        object.__setattr__(self, "precision_basis", pb)

    # ------------------------------------------------------------------
    # Core currency & unit metadata (delegated to core.units)
    # ------------------------------------------------------------------

    @property
    def _resolved(self) -> _ResolvedCurrencyUnit:
        return resolve_currency_unit(self.currency)

    @property
    def major_currency(self) -> CurrencyCode:
        """Canonical 3-letter ISO major currency code (e.g. ``GBP`` for ``GBp``)."""
        return self._resolved.major_currency

    @property
    def currency_definition(self) -> CurrencyDefinition:
        """Authoritative :class:`CurrencyDefinition` from ``core.units.currencies``."""
        return self._resolved.definition

    @property
    def minor_digits(self) -> int | None:
        """ISO-4217 currency precision (e.g. 2 for USD/EUR/GBP, 0 for JPY, 3 for KWD)."""
        return self._resolved.definition.minor_digits

    @property
    def is_fractional(self) -> bool:
        """True when denominated in a fractional/minor quotation unit such as ``GBp`` or ``USD_cent``."""
        return self._resolved.is_fractional

    @property
    def scale_to_major(self) -> Decimal:
        """Exact multiplicative factor converting 1 unit of ``currency`` to ``major_currency``."""
        return self._resolved.scale_to_major

    # ------------------------------------------------------------------
    # Sign predicates
    # ------------------------------------------------------------------

    @property
    def is_zero(self) -> bool:
        return self.amount == Decimal("0")

    @property
    def is_positive(self) -> bool:
        return self.amount > Decimal("0")

    @property
    def is_negative(self) -> bool:
        return self.amount < Decimal("0")

    # ------------------------------------------------------------------
    # Core Pint Quantity & fractional unit interop
    # ------------------------------------------------------------------

    def to_quantity(self) -> pint.Quantity:
        """Return an exact ``pint.Quantity`` in ``commodex.core.units.registry.ureg``."""
        return ureg.Quantity(self.amount, self.currency)

    @classmethod
    def from_quantity(
        cls,
        quantity: pint.Quantity,
        *,
        currency_label: str | None = None,
        precision_basis: MoneyPrecisionBasis = MoneyPrecisionBasis.EXACT,
    ) -> Money:
        """Construct :class:`Money` from a pure currency ``pint.Quantity`` in ``core.units``."""
        if not isinstance(quantity, pint.Quantity):
            raise TypeError(f"Expected pint.Quantity, got {type(quantity).__name__}")
        unit_str = str(quantity.units)
        mag = _exact_decimal(quantity.magnitude, "quantity.magnitude")
        if currency_label is not None:
            requested = resolve_currency_unit(currency_label)
            actual = resolve_currency_unit(unit_str)
            if requested.major_currency != actual.major_currency or requested.scale_to_major != actual.scale_to_major:
                raise ValueError(
                    f"currency_label {currency_label!r} does not match quantity unit {unit_str!r}"
                )
            unit_str = requested.unit
        return cls(amount=mag, currency=unit_str, precision_basis=precision_basis)

    def to_major(self) -> Money:
        """Convert a fractional quotation (e.g. ``250 GBp``) to its major ISO currency (``2.50 GBP``)."""
        if not self.is_fractional:
            return self
        major_qty = self.to_quantity().to(str(self.major_currency))
        return Money(
            amount=_exact_decimal(major_qty.magnitude, "major_amount"),
            currency=self.major_currency,
            precision_basis=self.precision_basis,
        )

    def to_unit(self, target_unit: str | CurrencyCode) -> Money:
        """Convert between major and fractional denominations of the SAME major currency (e.g. ``GBP <-> GBp``)."""
        target = resolve_currency_unit(target_unit)
        if target.major_currency != self.major_currency:
            raise ValueError(
                f"Cannot convert unit {self.currency!r} ({self.major_currency}) to {target.unit!r} "
                f"({target.major_currency}) without an explicit FX conversion; use Money.convert()"
            )
        if target.unit == self.currency:
            return self
        converted_qty = self.to_quantity().to(target.unit)
        return Money(
            amount=_exact_decimal(converted_qty.magnitude, "converted_amount"),
            currency=target.unit,
            precision_basis=self.precision_basis,
        )

    def is_economically_equal(self, other: Money) -> bool:
        """Compare equality after normalising fractional denominations of the same major currency."""
        if not isinstance(other, Money):
            return False
        if self.major_currency != other.major_currency:
            return False
        return self.to_major().amount == other.to_major().amount

    # ------------------------------------------------------------------
    # Explicit FX conversion
    # ------------------------------------------------------------------

    def convert(
        self,
        target_currency: str | CurrencyCode,
        *,
        fx_rate: Decimal | int | str | None = None,
        rate_pair: str | None = None,
        conversion: CurrencyConversion | None = None,
        fx_fixing: FXFixing | None = None,
        fx_rate_set: FXRateSet | None = None,
        rounding_mode: RoundingMode | None = None,
        decimal_places: int | None = None,
    ) -> Money:
        """Explicitly convert this :class:`Money` to ``target_currency`` using a supplied FX mechanism.

        Exactly one of ``fx_rate``, ``conversion``, ``fx_fixing``, or ``fx_rate_set`` must be supplied
        when the source and target major currencies differ.
        """
        target = resolve_currency_unit(target_currency)
        src_major = self.major_currency
        dst_major = target.major_currency

        if src_major == dst_major:
            result = self.to_unit(target.unit)
            if decimal_places is not None:
                return result.round_contractual(
                    decimal_places=decimal_places,
                    rounding_mode=rounding_mode or RoundingMode.HALF_EVEN,
                )
            return result

        supplied = sum(x is not None for x in (fx_rate, conversion, fx_fixing, fx_rate_set))
        if supplied != 1:
            raise errors.InvalidFXConversionError(
                f"Converting {src_major} -> {dst_major} requires exactly one explicit FX input: "
                "fx_rate, conversion, fx_fixing, or fx_rate_set"
            )

        if fx_rate is not None:
            raw_rate = _exact_decimal(fx_rate, "fx_rate")
            if raw_rate <= Decimal("0"):
                raise errors.InvalidFXConversionError(f"fx_rate must be positive (got {raw_rate})")
            if rate_pair is None:
                factor = raw_rate
            else:
                parts = [p.strip().upper() for p in rate_pair.split("/")]
                if len(parts) != 2:
                    raise errors.InvalidFXConversionError(f"rate_pair must have form 'BASE/QUOTE' (got {rate_pair!r})")
                base_c, quote_c = parts
                if base_c == str(src_major) and quote_c == str(dst_major):
                    factor = raw_rate
                elif base_c == str(dst_major) and quote_c == str(src_major):
                    factor = Decimal("1") / raw_rate
                else:
                    raise errors.InvalidFXConversionError(
                        f"rate_pair {rate_pair!r} does not connect {src_major} and {dst_major}"
                    )
        elif conversion is not None:
            if not isinstance(conversion, CurrencyConversion):
                raise TypeError("conversion must be a CurrencyConversion instance")
            if conversion.source_currency == src_major and conversion.target_currency == dst_major:
                factor = conversion.rate
            elif conversion.source_currency == dst_major and conversion.target_currency == src_major:
                factor = Decimal("1") / conversion.rate
            else:
                raise errors.InvalidFXConversionError(
                    f"CurrencyConversion ({conversion.source_currency}/{conversion.target_currency}) "
                    f"does not connect {src_major} and {dst_major}"
                )
        elif fx_fixing is not None:
            if not isinstance(fx_fixing, FXFixing):
                raise TypeError("fx_fixing must be an FXFixing instance")
            if fx_fixing.base == str(src_major) and fx_fixing.quote == str(dst_major):
                factor = fx_fixing.rate
            elif fx_fixing.base == str(dst_major) and fx_fixing.quote == str(src_major):
                factor = Decimal("1") / fx_fixing.rate
            else:
                raise errors.InvalidFXConversionError(
                    f"FXFixing ({fx_fixing.base}/{fx_fixing.quote}) does not connect {src_major} and {dst_major}"
                )
        else:
            assert fx_rate_set is not None
            if not isinstance(fx_rate_set, FXRateSet):
                raise TypeError("fx_rate_set must be an FXRateSet instance")
            factor = _rate_from_rate_set(fx_rate_set, str(src_major), str(dst_major))

        major_amount = self.to_major().amount * factor
        converted_major = Money(amount=major_amount, currency=dst_major, precision_basis=MoneyPrecisionBasis.EXACT)
        result = converted_major.to_unit(target.unit)
        if decimal_places is not None:
            return result.round_contractual(
                decimal_places=decimal_places,
                rounding_mode=rounding_mode or RoundingMode.HALF_EVEN,
            )
        return result

    # ------------------------------------------------------------------
    # Rounding: contractual, settlement, cash vs accounting precision
    # ------------------------------------------------------------------

    def round_contractual(
        self,
        *,
        decimal_places: int | None = None,
        increment: Decimal | int | str | None = None,
        rounding_mode: RoundingMode = RoundingMode.HALF_UP,
        precision_basis: MoneyPrecisionBasis = MoneyPrecisionBasis.CONTRACTUAL,
    ) -> Money:
        """Apply explicit contractual rounding by decimal places or tick increment."""
        rm = rounding_mode if isinstance(rounding_mode, RoundingMode) else RoundingMode(str(rounding_mode))
        if (decimal_places is None) == (increment is None):
            raise ValueError("Specify exactly one of decimal_places or increment for contractual rounding")
        if decimal_places is not None:
            if isinstance(decimal_places, bool) or not isinstance(decimal_places, int) or decimal_places < 0:
                raise ValueError(f"decimal_places must be an int >= 0 (got {decimal_places!r})")
            quantum = Decimal(10) ** (-decimal_places)
            rounded = self.amount.quantize(quantum, rounding=rm.decimal_rounding)
        else:
            assert increment is not None
            inc = _exact_decimal(increment, "increment")
            if inc <= Decimal("0"):
                raise ValueError(f"increment must be positive (got {inc})")
            rounded = (self.amount / inc).quantize(Decimal("1"), rounding=rm.decimal_rounding) * inc
        return Money(amount=rounded, currency=self.currency, precision_basis=precision_basis)

    def round_settlement(
        self,
        rule: CurrencySettlementRule | None = None,
        *,
        as_of: date | str | None = None,
        catalog: CurrencyCatalog = CURRENCY_CATALOG,
    ) -> Money:
        """Round via ``core.units.currencies.round_currency`` using ISO minor digits or an explicit settlement rule."""
        rounded_qty = round_currency(self.to_quantity(), rule=rule, as_of=as_of, catalog=catalog)
        basis = (
            MoneyPrecisionBasis.CASH
            if rule is None or rule.method in {"cash", "electronic"}
            else MoneyPrecisionBasis.CONTRACTUAL
        )
        return Money.from_quantity(rounded_qty, currency_label=self.currency, precision_basis=basis)

    def to_cash_precision(
        self,
        *,
        rule: CurrencySettlementRule | None = None,
        rounding_mode: RoundingMode | None = None,
        as_of: date | str | None = None,
    ) -> Money:
        """Round to settlement/cash precision (ISO currency minor digits or explicit cash settlement rule)."""
        if rule is not None:
            return self.round_settlement(rule=rule, as_of=as_of)
        if rounding_mode is not None:
            digits = self.minor_digits
            if digits is None:
                raise ValueError(
                    f"Currency {self.major_currency} has undefined ISO minor_digits; supply an explicit rule"
                )
            major_rounded = self.to_major().round_contractual(
                decimal_places=digits,
                rounding_mode=rounding_mode,
                precision_basis=MoneyPrecisionBasis.CASH,
            )
            return major_rounded.to_unit(self.currency)
        return self.round_settlement(rule=None, as_of=as_of)

    def to_accounting_precision(
        self,
        *,
        decimal_places: int = 4,
        rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
    ) -> Money:
        """Round to accounting/sub-ledger precision (default 4 decimal places, distinct from cash precision)."""
        return self.round_contractual(
            decimal_places=decimal_places,
            rounding_mode=rounding_mode,
            precision_basis=MoneyPrecisionBasis.ACCOUNTING,
        )

    # ------------------------------------------------------------------
    # Strict same-currency arithmetic & ordering
    # ------------------------------------------------------------------

    def _require_same_currency(self, other: Money, op: str) -> None:
        if not isinstance(other, Money):
            raise TypeError(f"Unsupported operand for {op}: expected Money, got {type(other).__name__}")
        if self.currency != other.currency:
            if self.major_currency == other.major_currency:
                raise errors.CurrencyMismatchError(
                    f"Cannot {op} Money in different denominations of {self.major_currency} "
                    f"({self.currency} vs {other.currency}); call .to_major() or .to_unit() explicitly"
                )
            raise errors.CurrencyMismatchError(
                f"Cannot {op} Money in different currencies ({self.currency} vs {other.currency}); "
                "apply an explicit FX conversion via Money.convert() first"
            )

    def __add__(self, other: Money) -> Money:
        self._require_same_currency(other, "add")
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._require_same_currency(other, "subtract")
        return Money(self.amount - other.amount, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.amount, self.currency, precision_basis=self.precision_basis)

    def __pos__(self) -> Money:
        return self

    def __abs__(self) -> Money:
        return Money(abs(self.amount), self.currency, precision_basis=self.precision_basis)

    def scale(self, factor: Decimal | int | str) -> Money:
        f = _exact_decimal(factor, "factor")
        return Money(self.amount * f, self.currency)

    def __mul__(self, factor: Decimal | int | str) -> Money:
        if isinstance(factor, Money):
            raise TypeError("Cannot multiply Money by Money")
        return self.scale(factor)

    def __rmul__(self, factor: Decimal | int | str) -> Money:
        if isinstance(factor, Money):
            raise TypeError("Cannot multiply Money by Money")
        return self.scale(factor)

    def __truediv__(self, other: Money | Decimal | int | str) -> Money | Decimal:
        if isinstance(other, Money):
            self._require_same_currency(other, "divide")
            if other.amount == Decimal("0"):
                raise ZeroDivisionError("Cannot divide Money by zero Money")
            return self.amount / other.amount
        divisor = _exact_decimal(other, "divisor")
        if divisor == Decimal("0"):
            raise ZeroDivisionError("Cannot divide Money by zero")
        return Money(self.amount / divisor, self.currency)

    def __lt__(self, other: Money) -> bool:
        self._require_same_currency(other, "compare")
        return self.amount < other.amount

    def __le__(self, other: Money) -> bool:
        self._require_same_currency(other, "compare")
        return self.amount <= other.amount

    def __gt__(self, other: Money) -> bool:
        self._require_same_currency(other, "compare")
        return self.amount > other.amount

    def __ge__(self, other: Money) -> bool:
        self._require_same_currency(other, "compare")
        return self.amount >= other.amount

    def __str__(self) -> str:
        return f"{self.currency} {format(self.amount.normalize(), 'f')}"


@dataclass(frozen=True)
class MoneyBasket:
    """Immutable multi-currency collection keeping separate monetary amounts per currency/denomination.

    Never collapses distinct currencies (e.g. ``USD`` and ``EUR``) into a single scalar without an
    explicit FX conversion call (:meth:`to_single_currency`).
    """

    amounts: Mapping[str, Money] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if not isinstance(self.amounts, Mapping):
            raise TypeError("MoneyBasket.amounts must be a Mapping[str, Money]")
        cleaned: dict[str, Money] = {}
        for k, v in sorted(self.amounts.items(), key=lambda kv: str(kv[0])):
            if not isinstance(v, Money):
                raise TypeError(f"MoneyBasket entries must be Money instances (got {type(v).__name__})")
            if str(k) != v.currency:
                raise ValueError(f"MoneyBasket key {k!r} does not match Money.currency {v.currency!r}")
            cleaned[v.currency] = v
        object.__setattr__(self, "amounts", MappingProxyType(cleaned))

    @classmethod
    def from_iterable(cls, items: Iterable[Money], *, drop_zero: bool = False) -> MoneyBasket:
        """Aggregate matching currencies while keeping distinct currencies strictly separate."""
        totals: dict[str, Money] = {}
        for item in items:
            if not isinstance(item, Money):
                raise TypeError(f"Expected Money in MoneyBasket, got {type(item).__name__}")
            if item.currency in totals:
                totals[item.currency] = totals[item.currency] + item
            else:
                totals[item.currency] = item
        if drop_zero:
            totals = {k: v for k, v in totals.items() if not v.is_zero}
        return cls(amounts=totals)

    @property
    def currencies(self) -> tuple[str, ...]:
        return tuple(self.amounts.keys())

    @property
    def is_empty(self) -> bool:
        return len(self.amounts) == 0

    @property
    def is_single_currency(self) -> bool:
        return len(self.amounts) == 1

    def get(self, currency: str | CurrencyCode) -> Money | None:
        resolved = resolve_currency_unit(currency)
        return self.amounts.get(resolved.unit)

    def __len__(self) -> int:
        return len(self.amounts)

    def __iter__(self) -> Iterator[Money]:
        return iter(self.amounts.values())

    def __contains__(self, currency: object) -> bool:
        if not isinstance(currency, str):
            return False
        try:
            resolved = resolve_currency_unit(currency)
        except ValueError:
            return False
        return resolved.unit in self.amounts

    def __add__(self, other: MoneyBasket | Money) -> MoneyBasket:
        if isinstance(other, Money):
            return MoneyBasket.from_iterable((*self.amounts.values(), other))
        if isinstance(other, MoneyBasket):
            return MoneyBasket.from_iterable((*self.amounts.values(), *other.amounts.values()))
        return NotImplemented

    def __sub__(self, other: MoneyBasket | Money) -> MoneyBasket:
        if isinstance(other, Money):
            return self + (-other)
        if isinstance(other, MoneyBasket):
            return self + (-other)
        return NotImplemented

    def __neg__(self) -> MoneyBasket:
        return MoneyBasket(amounts={k: -v for k, v in self.amounts.items()})

    def scale(self, factor: Decimal | int | str) -> MoneyBasket:
        f = _exact_decimal(factor, "factor")
        return MoneyBasket(amounts={k: v.scale(f) for k, v in self.amounts.items()})

    def normalize_fractional(self) -> MoneyBasket:
        """Convert all fractional quotations (e.g. ``GBp``) to their major ISO currency and combine matching majors."""
        return MoneyBasket.from_iterable(m.to_major() for m in self.amounts.values())

    def to_single_currency(
        self,
        target_currency: str | CurrencyCode,
        *,
        fx_rate_set: FXRateSet | None = None,
        conversions: Mapping[str, CurrencyConversion] | Iterable[CurrencyConversion] | None = None,
        rounding_mode: RoundingMode | None = None,
        decimal_places: int | None = None,
    ) -> Money:
        """Convert every entry in the basket to ``target_currency`` using explicit FX inputs."""
        target = resolve_currency_unit(target_currency)
        if self.is_empty:
            return Money(Decimal("0"), target.unit)

        conv_map: dict[tuple[str, str], CurrencyConversion] = {}
        if conversions is not None:
            conv_iter = conversions.values() if isinstance(conversions, Mapping) else conversions
            for conv in conv_iter:
                if not isinstance(conv, CurrencyConversion):
                    raise TypeError("conversions must contain CurrencyConversion instances")
                conv_map[(str(conv.source_currency), str(conv.target_currency))] = conv
                conv_map[(str(conv.target_currency), str(conv.source_currency))] = conv.inverted()

        total = Money(Decimal("0"), target.unit)
        for item in self.amounts.values():
            if item.major_currency == target.major_currency:
                converted = item.to_unit(target.unit)
            elif fx_rate_set is not None:
                converted = item.convert(target.unit, fx_rate_set=fx_rate_set)
            elif (str(item.major_currency), str(target.major_currency)) in conv_map:
                conv = conv_map[(str(item.major_currency), str(target.major_currency))]
                converted = item.convert(target.unit, conversion=conv)
            else:
                raise errors.InvalidFXConversionError(
                    f"No explicit FX conversion supplied for {item.major_currency} -> {target.major_currency}"
                )
            total = total + converted

        if decimal_places is not None:
            return total.round_contractual(
                decimal_places=decimal_places,
                rounding_mode=rounding_mode or RoundingMode.HALF_EVEN,
            )
        return total


CurrencyBasket = MoneyBasket


def convert_money(
    money: Money,
    target_currency: str | CurrencyCode,
    *,
    fx_rate: Decimal | int | str | None = None,
    rate_pair: str | None = None,
    conversion: CurrencyConversion | None = None,
    fx_fixing: FXFixing | None = None,
    fx_rate_set: FXRateSet | None = None,
    rounding_mode: RoundingMode | None = None,
    decimal_places: int | None = None,
) -> Money:
    """Functional wrapper around :meth:`Money.convert`."""
    if not isinstance(money, Money):
        raise TypeError(f"Expected Money, got {type(money).__name__}")
    return money.convert(
        target_currency,
        fx_rate=fx_rate,
        rate_pair=rate_pair,
        conversion=conversion,
        fx_fixing=fx_fixing,
        fx_rate_set=fx_rate_set,
        rounding_mode=rounding_mode,
        decimal_places=decimal_places,
    )


def sum_money(items: Iterable[Money], *, currency: str | CurrencyCode | None = None) -> Money:
    """Sum a homogeneous sequence of :class:`Money` amounts; rejects mixed currencies."""
    iterator = iter(items)
    try:
        first = next(iterator)
    except StopIteration:
        if currency is None:
            raise ValueError("sum_money requires currency when summing an empty iterable") from None
        return Money(Decimal("0"), str(currency))
    if not isinstance(first, Money):
        raise TypeError(f"Expected Money, got {type(first).__name__}")
    if currency is not None:
        resolved = resolve_currency_unit(currency)
        if first.currency != resolved.unit:
            raise ValueError(f"Expected Money in {resolved.unit}, got {first.currency}")
    acc = first
    for item in iterator:
        acc = acc + item
    return acc
