"""Explicit currency roles and multi-currency profiles backed by ``commodex.core.units``."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..identifiers import CurrencyCode
from ..money import resolve_currency_unit

__all__ = (
    "CurrencyRole",
    "MultiCurrencyProfile",
)


class CurrencyRole(StrEnum):
    """Distinct contractual, billing, settlement, collateral, and reporting currency roles."""

    QUOTATION = "quotation"
    CONTRACT = "contract"
    INVOICE = "invoice"
    SETTLEMENT = "settlement"
    COLLATERAL = "collateral"
    REPORTING = "reporting"


def _normalise_currency_token(token: str | CurrencyCode | None, *, allow_fractional: bool) -> str | None:
    if token is None:
        return None
    resolved = resolve_currency_unit(token)
    if resolved.is_fractional and not allow_fractional:
        raise ValueError(
            f"Fractional currency unit {token!r} is only permitted for quotation currency; "
            f"use major ISO currency {resolved.major_currency!r}"
        )
    return resolved.unit


@dataclass(frozen=True, slots=True, kw_only=True)
class MultiCurrencyProfile:
    """Explicit separation of quotation, contract, invoice, settlement, collateral, and reporting currencies."""

    quotation_currency: str | None = None
    contract_currency: CurrencyCode | None = None
    invoice_currency: CurrencyCode | None = None
    settlement_currency: CurrencyCode | None = None
    collateral_currency: CurrencyCode | None = None
    reporting_currency: CurrencyCode | None = None
    eligible_payment_currencies: tuple[CurrencyCode, ...] = ()

    def __post_init__(self) -> None:
        q = _normalise_currency_token(self.quotation_currency, allow_fractional=True)
        c = _normalise_currency_token(self.contract_currency, allow_fractional=False)
        i = _normalise_currency_token(self.invoice_currency, allow_fractional=False)
        s = _normalise_currency_token(self.settlement_currency, allow_fractional=False)
        col = _normalise_currency_token(self.collateral_currency, allow_fractional=False)
        rep = _normalise_currency_token(self.reporting_currency, allow_fractional=False)

        elig = tuple(
            CurrencyCode(_normalise_currency_token(tok, allow_fractional=False) or "")
            for tok in self.eligible_payment_currencies
        )
        if s is not None and elig and CurrencyCode(s) not in elig:
            elig = (CurrencyCode(s), *elig)

        object.__setattr__(self, "quotation_currency", q)
        object.__setattr__(self, "contract_currency", CurrencyCode(c) if c is not None else None)
        object.__setattr__(self, "invoice_currency", CurrencyCode(i) if i is not None else None)
        object.__setattr__(self, "settlement_currency", CurrencyCode(s) if s is not None else None)
        object.__setattr__(self, "collateral_currency", CurrencyCode(col) if col is not None else None)
        object.__setattr__(self, "reporting_currency", CurrencyCode(rep) if rep is not None else None)
        object.__setattr__(self, "eligible_payment_currencies", tuple(dict.fromkeys(elig)))

    def currency_for(self, role: CurrencyRole | str) -> str | None:
        """Return the configured currency token for a given :class:`CurrencyRole`."""
        r = role if isinstance(role, CurrencyRole) else CurrencyRole(str(role))
        return {
            CurrencyRole.QUOTATION: self.quotation_currency,
            CurrencyRole.CONTRACT: str(self.contract_currency) if self.contract_currency else None,
            CurrencyRole.INVOICE: str(self.invoice_currency) if self.invoice_currency else None,
            CurrencyRole.SETTLEMENT: str(self.settlement_currency) if self.settlement_currency else None,
            CurrencyRole.COLLATERAL: str(self.collateral_currency) if self.collateral_currency else None,
            CurrencyRole.REPORTING: str(self.reporting_currency) if self.reporting_currency else None,
        }[r]

    @property
    def is_cross_currency(self) -> bool:
        """True when configured roles span more than one major ISO currency."""
        majors: set[CurrencyCode] = set()
        for tok in (
            self.quotation_currency,
            self.contract_currency,
            self.invoice_currency,
            self.settlement_currency,
            self.collateral_currency,
            self.reporting_currency,
        ):
            if tok is not None:
                majors.add(resolve_currency_unit(tok).major_currency)
        return len(majors) > 1
