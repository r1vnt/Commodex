"""Roll gaps, roll ratios and the adjustment each contract carries.

For roll ``k`` from an old contract to a new one, both settlement prices
taken on the roll date from the same settlement:

    g_k = F_new - F_old          r_k = F_new / F_old

Adjustments are attached to contracts, not to dates. Each contract in the
series is one segment; a price from contract ``j`` is adjusted by:

* backward difference: the sum of ``g_k`` for every roll out of ``j`` or later;
* backward ratio: the product of ``r_k`` over the same rolls;
* forward difference: minus the sum of ``g_k`` for every roll into ``j`` or earlier;
* forward ratio: divided by the product of ``r_k`` over those rolls.

Because the roll date takes its value from exactly one contract (the
definition's roll-date convention decides which), the roll's adjustment
can never be applied to it twice. In a weighted roll each leg carries its
own contract's adjustment.

Ratio adjustment is refused when either roll price is zero or negative; it
never falls back to another method. A roll whose two prices are missing or
come from different settlements is unresolved, and so is every value whose
adjustment depends on it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from enum import StrEnum

from ..exceptions import InvalidFuturesPriceError, InvalidSeriesAdjustmentError
from ..settlement.prices import SettlementPrice
from .definition import AdjustmentDirection, AdjustmentMethod

__all__ = ["ContractAdjustment", "RollAdjustment", "RollStatus", "contract_adjustments", "measure_roll"]

_PRECISION = 34


class RollStatus(StrEnum):
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True, kw_only=True)
class RollAdjustment:
    index: int  # 1-based, in time order
    from_contract: str
    to_contract: str
    roll_date: date  # the day both prices are measured
    old_price: SettlementPrice | None
    new_price: SettlementPrice | None
    gap: Decimal | None
    ratio: Decimal | None
    status: RollStatus
    reason: str = ""


def measure_roll(index: int, from_contract: str, to_contract: str, roll_date: date, old: SettlementPrice | None,
                 new: SettlementPrice | None, method: AdjustmentMethod, *,
                 precision: int = _PRECISION) -> RollAdjustment:
    """Measure one roll. Unresolved (with the reason) unless both prices come from the same settlement."""
    def unresolved(reason):
        return RollAdjustment(index=index, from_contract=from_contract, to_contract=to_contract,
                              roll_date=roll_date, old_price=old, new_price=new, gap=None, ratio=None,
                              status=RollStatus.UNRESOLVED, reason=reason)

    missing = [c for c, p in ((from_contract, old), (to_contract, new)) if p is None]
    if missing:
        return unresolved(f"no settlement price on {roll_date} for {', '.join(missing)}")
    if old.session != new.session or old.kind != new.kind:
        return unresolved(f"prices from different settlements ({old.session} {old.kind.value} against "
                          f"{new.session} {new.kind.value})")
    if old.source and new.source and old.source != new.source:
        return unresolved(f"prices from different sources ({old.source}, {new.source})")
    ratio = None
    if method is AdjustmentMethod.RATIO:
        if old.price <= 0 or new.price <= 0:
            raise InvalidSeriesAdjustmentError(
                f"Roll {index} on {roll_date}: ratio adjustment needs positive prices ({from_contract} "
                f"{old.price}, {to_contract} {new.price}); choose difference or unadjusted explicitly")
        with localcontext() as ctx:
            ctx.prec = precision
            ratio = new.price / old.price
    return RollAdjustment(index=index, from_contract=from_contract, to_contract=to_contract, roll_date=roll_date,
                          old_price=old, new_price=new, gap=new.price - old.price, ratio=ratio,
                          status=RollStatus.RESOLVED)


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractAdjustment:
    """What every price of one contract segment is adjusted by."""

    contract: str
    segment: int  # 0 for the first contract held
    addend: Decimal = Decimal(0)  # difference methods
    factor: Decimal = Decimal(1)  # ratio methods
    resolved: bool = True
    depends_on: tuple[int, ...] = ()  # the rolls this adjustment uses
    precision: int = _PRECISION

    def apply(self, price: Decimal) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = self.precision
            return price * self.factor + self.addend


def contract_adjustments(segments: tuple[str, ...], rolls: tuple[RollAdjustment, ...], method: AdjustmentMethod,
                         direction: AdjustmentDirection, *,
                         precision: int = _PRECISION) -> tuple[ContractAdjustment, ...]:
    """One adjustment per segment. ``rolls[k]`` moves from ``segments[k]`` to ``segments[k + 1]``.

    A contract may appear in more than one segment (a series that rolls back
    into it later); each segment gets its own adjustment.
    """
    if len(rolls) != max(len(segments) - 1, 0):
        raise InvalidFuturesPriceError("Each roll joins two consecutive segments")
    out = []
    for j, contract in enumerate(segments):
        if method is AdjustmentMethod.UNADJUSTED:
            out.append(ContractAdjustment(contract=contract, segment=j, precision=precision))
            continue
        used = rolls[j:] if direction is AdjustmentDirection.BACKWARD else rolls[:j]
        resolved = all(r.status is RollStatus.RESOLVED for r in used)
        addend, factor = Decimal(0), Decimal(1)
        if resolved:
            with localcontext() as ctx:
                ctx.prec = precision
                if method is AdjustmentMethod.DIFFERENCE:
                    total = sum((r.gap for r in used), Decimal(0))
                    addend = total if direction is AdjustmentDirection.BACKWARD else -total
                else:
                    product = Decimal(1)
                    for r in used:
                        product *= r.ratio
                    factor = product if direction is AdjustmentDirection.BACKWARD else 1 / product
        out.append(ContractAdjustment(contract=contract, segment=j, addend=addend, factor=factor,
                                      resolved=resolved, depends_on=tuple(r.index for r in used),
                                      precision=precision))
    return tuple(out)
