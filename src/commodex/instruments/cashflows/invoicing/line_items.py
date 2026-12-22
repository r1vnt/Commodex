"""Factories and transforms for invoice line items.

:class:`~.models.InvoiceLineItem` is general: every amount field is
available on every line. These helpers build the common shapes correctly
(a commodity line priced by quantity, a flat service charge, a tax line from a
rate, a discount or credit with no gross) and transform existing lines
(scale for a provisional percentage, copy with new ids for a reversal, total by
kind). Nothing here rounds unless asked, so totals stay exact.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal
from types import MappingProxyType
from typing import Any

from ..identifiers import CurrencyCode
from ..metadata import DateWindow
from ..money import _exact_decimal
from .enums import InvoiceLineKind
from .models import InvoiceLineItem

__all__ = [
    "CHARGE_KINDS",
    "charge_line",
    "commodity_line",
    "credit_line",
    "discount_line",
    "line_totals_by_kind",
    "renumber_lines",
    "scale_line_item",
    "tax_line",
]

_ZERO = Decimal("0")

CHARGE_KINDS = frozenset({
    InvoiceLineKind.SERVICE, InvoiceLineKind.FREIGHT, InvoiceLineKind.STORAGE, InvoiceLineKind.PROCESSING,
    InvoiceLineKind.CAPACITY, InvoiceLineKind.INSTALMENT, InvoiceLineKind.TRUE_UP, InvoiceLineKind.DUTY,
    InvoiceLineKind.FEE, InvoiceLineKind.PENALTY, InvoiceLineKind.INTEREST, InvoiceLineKind.OTHER,
})
"""Line kinds billed as a flat gross amount."""


def _round(value: Decimal, places: int | None) -> Decimal:
    if places is None:
        return value
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def commodity_line(
    line_item_id: str,
    *,
    currency: CurrencyCode | str,
    quantity: Decimal | int | str,
    quantity_unit: str,
    unit_price: Decimal | int | str,
    description: str | None = None,
    commodity_id: str | None = None,
    delivery_period: DateWindow | None = None,
    delivery_location_id: str | None = None,
    decimal_places: int | None = None,
    **amounts: Any,
) -> InvoiceLineItem:
    """Quantity × unit price, optionally rounded to ``decimal_places``.

    Extra keyword amounts (``tax_amount``, ``discount_amount``...) pass through.
    """
    qty = _exact_decimal(quantity, "quantity")
    price = _exact_decimal(unit_price, "unit_price")
    return InvoiceLineItem(
        line_item_id=line_item_id,
        kind=InvoiceLineKind.COMMODITY,
        description=description or f"{qty} {quantity_unit} {commodity_id or 'commodity'} @ {price}",
        currency=currency,
        commodity_quantity=qty,
        quantity_unit=quantity_unit,
        unit_price=price,
        gross_amount=_round(qty * price, decimal_places),
        commodity_id=commodity_id,
        delivery_period=delivery_period,
        delivery_location_id=delivery_location_id,
        **amounts,
    )


def charge_line(
    line_item_id: str,
    kind: InvoiceLineKind | str,
    amount: Decimal | int | str,
    *,
    currency: CurrencyCode | str,
    description: str,
    **fields: Any,
) -> InvoiceLineItem:
    """A flat charge (freight, storage, fee, penalty...). Discounts, credits and taxes have their own helpers."""
    k = InvoiceLineKind(kind)
    if k not in CHARGE_KINDS:
        raise ValueError(f"{k.value} is not a flat charge kind; use the matching helper")
    return InvoiceLineItem(
        line_item_id=line_item_id, kind=k, description=description, currency=currency,
        gross_amount=_exact_decimal(amount, "amount"), **fields,
    )


def tax_line(
    line_item_id: str,
    *,
    base_amount: Decimal | int | str,
    rate: Decimal | int | str,
    currency: CurrencyCode | str,
    description: str,
    decimal_places: int | None = None,
    **fields: Any,
) -> InvoiceLineItem:
    """Tax of ``base_amount × rate`` on a line with no gross of its own."""
    base = _exact_decimal(base_amount, "base_amount")
    r = _exact_decimal(rate, "rate")
    if r < _ZERO:
        raise ValueError("Tax rate must be non-negative")
    attrs = dict(fields.pop("attributes", {}) or {})
    attrs.update({"tax_base": str(base), "tax_rate": str(r)})
    return InvoiceLineItem(
        line_item_id=line_item_id, kind=InvoiceLineKind.TAX, description=description, currency=currency,
        gross_amount=_ZERO, tax_amount=_round(abs(base) * r, decimal_places), attributes=attrs, **fields,
    )


def discount_line(
    line_item_id: str, amount: Decimal | int | str, *, currency: CurrencyCode | str, description: str, **fields: Any,
) -> InvoiceLineItem:
    """A discount that reduces the invoice total by ``amount``."""
    return InvoiceLineItem(
        line_item_id=line_item_id, kind=InvoiceLineKind.DISCOUNT, description=description, currency=currency,
        gross_amount=_ZERO, discount_amount=_exact_decimal(amount, "amount"), **fields,
    )


def credit_line(
    line_item_id: str, amount: Decimal | int | str, *, currency: CurrencyCode | str, description: str, **fields: Any,
) -> InvoiceLineItem:
    """A credit that reduces the invoice total by ``amount`` (e.g. a prior overpayment)."""
    return InvoiceLineItem(
        line_item_id=line_item_id, kind=InvoiceLineKind.CREDIT, description=description, currency=currency,
        gross_amount=_ZERO, credit_amount=_exact_decimal(amount, "amount"), **fields,
    )


def scale_line_item(
    item: InvoiceLineItem,
    factor: Decimal | int | str,
    *,
    line_item_id: str | None = None,
    decimal_places: int | None = None,
) -> InvoiceLineItem:
    """Every amount multiplied by ``factor``; quantity and unit price are kept.

    Used for provisional percentages, where the buyer is billed e.g. 90% of the
    estimated value of the full quantity. The gross becomes explicit, so it no
    longer equals quantity × price.
    """
    f = _exact_decimal(factor, "factor")
    if f < _ZERO:
        raise ValueError("factor must be non-negative")
    assert item.gross_amount is not None
    attrs = dict(item.attributes)
    if f != 1:
        attrs["scale_factor"] = str(f)
    return replace(
        item,
        line_item_id=line_item_id or item.line_item_id,
        gross_amount=_round(item.gross_amount * f, decimal_places),
        discount_amount=_round(item.discount_amount * f, decimal_places),
        credit_amount=_round(item.credit_amount * f, decimal_places),
        adjustment_amount=_round(item.adjustment_amount * f, decimal_places),
        tax_amount=_round(item.tax_amount * f, decimal_places),
        other_charges_amount=_round(item.other_charges_amount * f, decimal_places),
        attributes=MappingProxyType(attrs),
    )


def renumber_lines(items: Iterable[InvoiceLineItem], prefix: str = "LINE") -> tuple[InvoiceLineItem, ...]:
    """Copies with ids ``PREFIX-1``, ``PREFIX-2``..., keeping each original id in ``attributes["source_line_item_id"]``."""
    out = []
    for i, item in enumerate(items, 1):
        attrs = dict(item.attributes)
        attrs.setdefault("source_line_item_id", item.line_item_id)
        out.append(replace(item, line_item_id=f"{prefix}-{i}", attributes=MappingProxyType(attrs)))
    return tuple(out)


def line_totals_by_kind(items: Sequence[InvoiceLineItem]) -> Mapping[InvoiceLineKind, Decimal]:
    """``total_amount`` per line kind, in enum order. Lines must share one currency."""
    if len({i.currency for i in items}) > 1:
        raise ValueError("Line items span several currencies")
    totals: dict[InvoiceLineKind, Decimal] = {}
    for item in items:
        totals[item.kind] = totals.get(item.kind, _ZERO) + item.total_amount
    return MappingProxyType({k: totals[k] for k in InvoiceLineKind if k in totals})
