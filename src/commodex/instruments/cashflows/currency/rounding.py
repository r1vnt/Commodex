"""Configurable multi-level rounding across unit prices, quantities, cashflows, invoices, FX, and final payments."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ....core.conventions.enums import RoundingMode
from ....core.units.currencies import CurrencySettlementRule, round_currency
from ....core.units.registry import ureg
from ..identifiers import CurrencyCode
from ..money import Money, _exact_decimal, resolve_currency_unit

__all__ = (
    "RoundingLevel",
    "LevelRoundingRule",
    "RoundingAuditRecord",
    "ConsiderationRoundingResult",
    "RoundingSchedule",
    "round_decimal_value",
    "round_monetary_value",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class RoundingLevel(StrEnum):
    """Distinct calculation stages at which contractual rounding may be configured."""

    UNIT_PRICE = "unit_price"
    QUANTITY = "quantity"
    INDIVIDUAL_CASHFLOW = "individual_cashflow"
    INVOICE_LINE = "invoice_line"
    CONSOLIDATED_INVOICE = "consolidated_invoice"
    FX_CONVERSION = "fx_conversion"
    FINAL_PAYMENT = "final_payment"


@dataclass(frozen=True, slots=True, kw_only=True)
class LevelRoundingRule:
    """Declarative rounding policy for a single :class:`RoundingLevel`."""

    level: RoundingLevel
    decimal_places: int | None = None
    increment: Decimal | None = None
    settlement_rule: CurrencySettlementRule | None = None
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN
    use_currency_minor_digits: bool = False
    enabled: bool = True
    preserve_unrounded: bool = True

    def __post_init__(self) -> None:
        lvl = self.level if isinstance(self.level, RoundingLevel) else RoundingLevel(str(self.level))
        rm = (
            self.rounding_mode
            if isinstance(self.rounding_mode, RoundingMode)
            else RoundingMode(str(self.rounding_mode))
        )

        if self.decimal_places is not None:
            if (
                not isinstance(self.decimal_places, int)
                or isinstance(self.decimal_places, bool)
                or self.decimal_places < 0
            ):
                raise ValueError(f"decimal_places must be an integer >= 0 (got {self.decimal_places!r})")

        inc: Decimal | None = None
        if self.increment is not None:
            inc = _exact_decimal(self.increment, "LevelRoundingRule.increment")
            if inc <= _ZERO:
                raise ValueError(f"increment must be > 0 (got {inc})")

        if self.settlement_rule is not None and not isinstance(self.settlement_rule, CurrencySettlementRule):
            raise TypeError("settlement_rule must be a CurrencySettlementRule or None")

        configured = sum(
            [
                self.decimal_places is not None,
                inc is not None,
                self.settlement_rule is not None,
                self.use_currency_minor_digits,
            ]
        )
        if self.enabled and configured == 0:
            raise ValueError(
                f"Enabled LevelRoundingRule for {lvl.value} requires decimal_places, increment, "
                "settlement_rule, or use_currency_minor_digits=True"
            )
        if configured > 1:
            raise ValueError(
                "Specify at most one of decimal_places, increment, settlement_rule, or use_currency_minor_digits"
            )

        object.__setattr__(self, "level", lvl)
        object.__setattr__(self, "rounding_mode", rm)
        object.__setattr__(self, "increment", inc)


@dataclass(frozen=True, slots=True, kw_only=True)
class RoundingAuditRecord:
    """Immutable audit record preserving both unrounded and rounded values and the exact rounding delta."""

    level: RoundingLevel
    unrounded_value: Decimal
    rounded_value: Decimal
    rounding_difference: Decimal
    rounding_mode: RoundingMode
    was_rounded: bool
    decimal_places: int | None = None
    increment: Decimal | None = None
    currency: CurrencyCode | None = None

    @property
    def unrounded_money(self) -> Money | None:
        return Money(self.unrounded_value, self.currency) if self.currency is not None else None

    @property
    def rounded_money(self) -> Money | None:
        return Money(self.rounded_value, self.currency) if self.currency is not None else None


def round_decimal_value(
    value: Decimal | int | str,
    *,
    level: RoundingLevel,
    decimal_places: int | None = None,
    increment: Decimal | None = None,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
    currency: CurrencyCode | str | None = None,
) -> RoundingAuditRecord:
    """Round an exact Decimal by decimal places or increment while preserving unrounded audit state."""
    unrounded = _exact_decimal(value, "value")
    lvl = level if isinstance(level, RoundingLevel) else RoundingLevel(str(level))
    rm = rounding_mode if isinstance(rounding_mode, RoundingMode) else RoundingMode(str(rounding_mode))
    dec_mode = rm.decimal_rounding
    curr_code = resolve_currency_unit(currency).major_currency if currency is not None else None

    if increment is not None:
        inc = _exact_decimal(increment, "increment")
        if inc <= _ZERO:
            raise ValueError("increment must be > 0")
        rounded = (unrounded / inc).quantize(_ONE, rounding=dec_mode) * inc
        return RoundingAuditRecord(
            level=lvl,
            unrounded_value=unrounded,
            rounded_value=rounded,
            rounding_difference=rounded - unrounded,
            rounding_mode=rm,
            was_rounded=True,
            increment=inc,
            currency=curr_code,
        )

    if decimal_places is not None:
        if not isinstance(decimal_places, int) or isinstance(decimal_places, bool) or decimal_places < 0:
            raise ValueError("decimal_places must be an integer >= 0")
        quantum = Decimal(1).scaleb(-decimal_places)
        rounded = unrounded.quantize(quantum, rounding=dec_mode)
        return RoundingAuditRecord(
            level=lvl,
            unrounded_value=unrounded,
            rounded_value=rounded,
            rounding_difference=rounded - unrounded,
            rounding_mode=rm,
            was_rounded=True,
            decimal_places=decimal_places,
            currency=curr_code,
        )

    return RoundingAuditRecord(
        level=lvl,
        unrounded_value=unrounded,
        rounded_value=unrounded,
        rounding_difference=_ZERO,
        rounding_mode=rm,
        was_rounded=False,
        currency=curr_code,
    )


def round_monetary_value(
    value: Decimal | int | str,
    currency: CurrencyCode | str,
    rule: LevelRoundingRule,
    *,
    as_of: date | None = None,
) -> RoundingAuditRecord:
    """Apply a :class:`LevelRoundingRule` to a monetary value, reusing ``core.units.currencies.round_currency``."""
    unrounded = _exact_decimal(value, "value")
    resolved = resolve_currency_unit(currency)

    if not rule.enabled:
        return RoundingAuditRecord(
            level=rule.level,
            unrounded_value=unrounded,
            rounded_value=unrounded,
            rounding_difference=_ZERO,
            rounding_mode=rule.rounding_mode,
            was_rounded=False,
            currency=resolved.major_currency,
        )

    if rule.settlement_rule is not None:
        qty = ureg.Quantity(unrounded, resolved.major_currency)
        rounded_qty = round_currency(qty, rule=rule.settlement_rule, as_of=as_of)
        rounded = _exact_decimal(rounded_qty.magnitude, "rounded_value")
        return RoundingAuditRecord(
            level=rule.level,
            unrounded_value=unrounded,
            rounded_value=rounded,
            rounding_difference=rounded - unrounded,
            rounding_mode=rule.rounding_mode,
            was_rounded=True,
            increment=rule.settlement_rule.increment,
            currency=resolved.major_currency,
        )

    if rule.use_currency_minor_digits:
        digits = resolved.definition.minor_digits
        if digits is None:
            raise ValueError(
                f"Currency {resolved.major_currency} has no ISO minor_digits; specify decimal_places or settlement_rule"
            )
        return round_decimal_value(
            unrounded,
            level=rule.level,
            decimal_places=digits,
            rounding_mode=rule.rounding_mode,
            currency=resolved.major_currency,
        )

    return round_decimal_value(
        unrounded,
        level=rule.level,
        decimal_places=rule.decimal_places,
        increment=rule.increment,
        rounding_mode=rule.rounding_mode,
        currency=resolved.major_currency,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ConsiderationRoundingResult:
    """Auditable quantity × unit_price calculation preserving unrounded and rounded figures at each stage."""

    currency: CurrencyCode
    quantity_audit: RoundingAuditRecord
    unit_price_audit: RoundingAuditRecord
    unrounded_consideration: Decimal
    consideration_audit: RoundingAuditRecord

    @property
    def final_amount(self) -> Decimal:
        return self.consideration_audit.rounded_value


@dataclass(frozen=True, slots=True, kw_only=True)
class RoundingSchedule:
    """Configurable multi-level rounding policy covering all 7 contractual calculation stages."""

    rules: Mapping[RoundingLevel, LevelRoundingRule] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        normalised: dict[RoundingLevel, LevelRoundingRule] = {}
        for k, v in self.rules.items():
            lvl = k if isinstance(k, RoundingLevel) else RoundingLevel(str(k))
            if not isinstance(v, LevelRoundingRule):
                raise TypeError(f"Expected LevelRoundingRule for {lvl.value}, got {type(v).__name__}")
            if v.level != lvl:
                raise ValueError(f"Rule level ({v.level.value}) does not match key ({lvl.value})")
            normalised[lvl] = v
        object.__setattr__(self, "rules", MappingProxyType(normalised))

    @classmethod
    def from_rules(cls, *rules: LevelRoundingRule) -> RoundingSchedule:
        return cls(rules={r.level: r for r in rules})

    def rule_for(self, level: RoundingLevel | str) -> LevelRoundingRule | None:
        lvl = level if isinstance(level, RoundingLevel) else RoundingLevel(str(level))
        return self.rules.get(lvl)

    def apply(
        self,
        level: RoundingLevel | str,
        value: Decimal | int | str,
        *,
        currency: CurrencyCode | str | None = None,
        as_of: date | None = None,
    ) -> RoundingAuditRecord:
        """Apply the configured rule for `level` (or pass through unrounded if unconfigured/disabled)."""
        lvl = level if isinstance(level, RoundingLevel) else RoundingLevel(str(level))
        unrounded = _exact_decimal(value, "value")
        rule = self.rules.get(lvl)
        if rule is None or not rule.enabled:
            curr_code = resolve_currency_unit(currency).major_currency if currency is not None else None
            return RoundingAuditRecord(
                level=lvl,
                unrounded_value=unrounded,
                rounded_value=unrounded,
                rounding_difference=_ZERO,
                rounding_mode=RoundingMode.HALF_EVEN,
                was_rounded=False,
                currency=curr_code,
            )
        if currency is not None and (rule.settlement_rule is not None or rule.use_currency_minor_digits):
            return round_monetary_value(unrounded, currency, rule, as_of=as_of)
        return round_decimal_value(
            unrounded,
            level=lvl,
            decimal_places=rule.decimal_places,
            increment=rule.increment,
            rounding_mode=rule.rounding_mode,
            currency=currency,
        )

    def compute_consideration(
        self,
        quantity: Decimal | int | str,
        unit_price: Decimal | int | str,
        *,
        currency: CurrencyCode | str,
        output_level: RoundingLevel = RoundingLevel.INDIVIDUAL_CASHFLOW,
        as_of: date | None = None,
    ) -> ConsiderationRoundingResult:
        """Evaluate `quantity * unit_price` applying configured QUANTITY, UNIT_PRICE, and output-level rounding."""
        curr = resolve_currency_unit(currency).major_currency
        qty_audit = self.apply(RoundingLevel.QUANTITY, quantity)
        price_audit = self.apply(RoundingLevel.UNIT_PRICE, unit_price, currency=curr, as_of=as_of)
        unrounded_product = qty_audit.rounded_value * price_audit.rounded_value
        out_audit = self.apply(output_level, unrounded_product, currency=curr, as_of=as_of)
        return ConsiderationRoundingResult(
            currency=curr,
            quantity_audit=qty_audit,
            unit_price_audit=price_audit,
            unrounded_consideration=unrounded_product,
            consideration_audit=out_audit,
        )

    def round_consolidated_invoice(
        self,
        line_amounts: Sequence[Decimal | int | str],
        *,
        currency: CurrencyCode | str,
        as_of: date | None = None,
    ) -> tuple[tuple[RoundingAuditRecord, ...], RoundingAuditRecord]:
        """Round each invoice line at `INVOICE_LINE` level, then sum and round at `CONSOLIDATED_INVOICE` level."""
        line_audits = tuple(
            self.apply(RoundingLevel.INVOICE_LINE, amt, currency=currency, as_of=as_of)
            for amt in line_amounts
        )
        line_sum = sum((a.rounded_value for a in line_audits), _ZERO)
        consolidated_audit = self.apply(
            RoundingLevel.CONSOLIDATED_INVOICE, line_sum, currency=currency, as_of=as_of
        )
        return line_audits, consolidated_audit

    def round_final_payment(
        self,
        amount: Decimal | int | str,
        *,
        currency: CurrencyCode | str,
        as_of: date | None = None,
    ) -> RoundingAuditRecord:
        """Apply final payment-level rounding (e.g. currency settlement increment or cash rounding)."""
        return self.apply(RoundingLevel.FINAL_PAYMENT, amount, currency=currency, as_of=as_of)
