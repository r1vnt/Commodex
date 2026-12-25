"""Display symbols: parsing ``CLZ7``-style codes and keeping them apart from contract identity.

A symbol is a root, a month code and a year code. A one- or two-digit year
repeats, so parsing it needs a core :class:`YearResolutionContext` (a
reference date and policy); a four-digit year does not. Symbols are aliases:
:class:`SymbolBook` maps each symbol, over a validity period, to a
:class:`ContractIdentity`. A renamed contract keeps its identity under a new
symbol, and a reused symbol points at a different identity only in a later
period; the same symbol can never mean two contracts at once.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from ....core.calendar.prompts.month_codes import decode_month, month_number_to_code
from ....core.calendar.prompts.year_codes import (
    YearResolutionContext,
    encode_year,
    resolve_contract_year,
)
from ....core.calendar.types import YearMonth
from ..exceptions import AmbiguousContractSymbolError, FuturesValidationError
from ..identifiers import ContractIdentity

__all__ = ["ParsedSymbol", "SymbolAlias", "SymbolBook", "format_symbol", "parse_symbol"]

@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedSymbol:
    symbol: str
    root: str
    contract_month: YearMonth
    year_digits: int


def parse_symbol(symbol: str, *, roots: Iterable[str], context: YearResolutionContext | None = None
                 ) -> ParsedSymbol:
    """Split ``symbol`` into a known root, its contract month and year.

    ``roots`` are the product roots the caller recognises (so ``CLZ7`` is
    root ``CL``, not ``C``). One- and two-digit years are resolved with
    ``context``; without one they are refused rather than guessed.
    """
    if not isinstance(symbol, str) or not symbol.strip():
        raise FuturesValidationError("A symbol is a non-empty string")
    text = symbol.strip().upper()
    known = sorted({r.strip().upper() for r in roots}, key=len, reverse=True)
    root = next((r for r in known if text.startswith(r) and _rest_ok(text[len(r):])), None)
    if root is None:
        raise FuturesValidationError(f"{symbol!r} does not start with a known root and a month and year code")
    rest = text[len(root):]
    month = decode_month(rest[0])
    year_code = rest[1:]
    if len(year_code) < 4 and context is None:
        raise FuturesValidationError(
            f"{symbol!r} has a {len(year_code)}-digit year: supply a YearResolutionContext to resolve it")
    year = resolve_contract_year(year_code, context=context, contract_month=month) if len(year_code) < 4 \
        else int(year_code)
    if isinstance(year, tuple):
        raise AmbiguousContractSymbolError(f"{symbol!r} is ambiguous: candidate years {year}")
    return ParsedSymbol(symbol=text, root=root, contract_month=YearMonth(year, month), year_digits=len(year_code))


def _rest_ok(rest: str) -> bool:
    """A month code followed by a 1-, 2- or 4-digit year."""
    return len(rest) >= 2 and rest[0] in "FGHJKMNQUVXZ" and rest[1:].isdigit() and len(rest[1:]) in (1, 2, 4)


def format_symbol(root: str, contract_month: YearMonth, *, digits: int = 1) -> str:
    """``root`` + month code + year code, e.g. ``CLZ7`` (digits 1, 2 or 4)."""
    if digits not in (1, 2, 4):
        raise FuturesValidationError("A year code has 1, 2 or 4 digits")
    year = f"{contract_month.year:04d}"[-digits:] if digits < 4 else encode_year(contract_month.year, digits=4)
    return f"{root.strip().upper()}{month_number_to_code(contract_month.month).value}{year}"


@dataclass(frozen=True, slots=True, kw_only=True)
class SymbolAlias:
    """``symbol`` names ``identity`` on ``venue_id`` from ``valid_from`` until ``valid_to`` (exclusive)."""

    symbol: str
    identity: ContractIdentity
    valid_from: date
    valid_to: date | None = None
    venue_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise FuturesValidationError("An alias has a symbol")
        object.__setattr__(self, "symbol", self.symbol.strip().upper())
        if not isinstance(self.identity, ContractIdentity):
            raise FuturesValidationError("An alias points at a ContractIdentity")
        if type(self.valid_from) is not date or (self.valid_to is not None and type(self.valid_to) is not date):
            raise FuturesValidationError("Alias validity is given as dates")
        if self.valid_to is not None and self.valid_to <= self.valid_from:
            raise FuturesValidationError("An alias ends after it starts")
        if self.venue_id is None:
            object.__setattr__(self, "venue_id", self.identity.venue_id)

    def valid_on(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day < self.valid_to)

    def overlaps(self, other: SymbolAlias) -> bool:
        return (self.valid_to is None or other.valid_from < self.valid_to) and \
            (other.valid_to is None or self.valid_from < other.valid_to)


@dataclass(frozen=True, slots=True)
class SymbolBook:
    """Symbol aliases over time; resolving a symbol always gives the internal identity."""

    aliases: tuple[SymbolAlias, ...] = ()

    def __post_init__(self):
        aliases = tuple(sorted(self.aliases, key=lambda a: (a.venue_id, a.symbol, a.valid_from)))
        if not all(isinstance(a, SymbolAlias) for a in aliases):
            raise FuturesValidationError("A symbol book holds SymbolAlias records")
        for i, a in enumerate(aliases):
            for b in aliases[i + 1:]:
                if (a.venue_id, a.symbol) == (b.venue_id, b.symbol) and a.overlaps(b) and a.identity != b.identity:
                    raise FuturesValidationError(
                        f"{a.symbol} on {a.venue_id} cannot name two contracts at once ({a.valid_from} onwards)")
        object.__setattr__(self, "aliases", aliases)

    def with_alias(self, alias: SymbolAlias) -> SymbolBook:
        return SymbolBook((*self.aliases, alias))

    def rename(self, identity: ContractIdentity, new_symbol: str, effective: date) -> SymbolBook:
        """Close the identity's current symbols at ``effective`` and open ``new_symbol`` from then."""
        kept = []
        for a in self.aliases:
            if a.identity == identity and a.valid_on(effective):
                if a.valid_from >= effective:
                    continue
                a = SymbolAlias(symbol=a.symbol, identity=a.identity, valid_from=a.valid_from, valid_to=effective,
                                venue_id=a.venue_id)
            kept.append(a)
        return SymbolBook((*kept, SymbolAlias(symbol=new_symbol, identity=identity, valid_from=effective)))

    def resolve(self, symbol: str, on: date, *, venue_id: str | None = None) -> ContractIdentity:
        """The identity ``symbol`` names on ``on`` (optionally on one venue)."""
        text = symbol.strip().upper()
        hits = {a.identity for a in self.aliases
                if a.symbol == text and a.valid_on(on) and (venue_id is None or a.venue_id == venue_id)}
        if not hits:
            raise FuturesValidationError(f"{text} names no contract on {on}")
        if len(hits) > 1:
            raise FuturesValidationError(f"{text} names contracts on several venues on {on}; give venue_id")
        return hits.pop()

    def symbols_for(self, identity: ContractIdentity, on: date | None = None) -> tuple[str, ...]:
        """Symbols of ``identity`` (on ``on``, or ever)."""
        return tuple(dict.fromkeys(a.symbol for a in self.aliases
                                   if a.identity == identity and (on is None or a.valid_on(on))))
