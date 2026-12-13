"""Parent and child trade allocation conventions."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import time
from decimal import Decimal, ROUND_DOWN

from .enums import (
    AllocationMethod,
    AllocationPriceBasis,
    AllocationRemainderPolicy,
)

__all__ = [
    "AllocationConvention",
    "AllocationSplit",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


@dataclass(frozen=True, slots=True)
class AllocationSplit:
    """Target child account and weight or explicit quantity for a parent trade allocation."""

    child_account_id: str
    weight: Decimal | None = None
    quantity: Decimal | None = None
    clearing_account_reference: str | None = None

    def __post_init__(self) -> None:
        w = _decimal(self.weight, "weight") if self.weight is not None else None
        q = _decimal(self.quantity, "quantity") if self.quantity is not None else None
        if w is None and q is None:
            raise ValueError("AllocationSplit requires weight or quantity")
        if w is not None and w <= 0:
            raise ValueError("weight must be positive")
        if q is not None and q <= 0:
            raise ValueError("quantity must be positive")

        object.__setattr__(
            self, "child_account_id", _text(self.child_account_id, "child_account_id")
        )
        object.__setattr__(self, "weight", w)
        object.__setattr__(self, "quantity", q)
        object.__setattr__(
            self,
            "clearing_account_reference",
            _opt_text(self.clearing_account_reference, "clearing_account_reference"),
        )


@dataclass(frozen=True, slots=True)
class AllocationConvention:
    """Rules governing parent-to-child trade allocation and give-up handling."""

    allocation_permitted: bool = True
    method: AllocationMethod = AllocationMethod.PRO_RATA
    price_basis: AllocationPriceBasis = AllocationPriceBasis.WEIGHTED_AVERAGE_PRICE
    remainder_policy: AllocationRemainderPolicy = AllocationRemainderPolicy.LAST_CHILD
    quantity_increment: Decimal = Decimal("1")
    preserve_parent_trade_id: bool = True
    preserve_parent_direction: bool = True
    allow_give_up_allocation: bool = False
    allocation_cutoff_time: time | None = None
    timezone: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        for flag_name in (
            "allocation_permitted",
            "preserve_parent_trade_id",
            "preserve_parent_direction",
            "allow_give_up_allocation",
        ):
            if type(getattr(self, flag_name)) is not bool:
                raise TypeError(f"{flag_name} must be bool")
        inc = _decimal(self.quantity_increment, "quantity_increment")
        if inc <= 0:
            raise ValueError("quantity_increment must be positive")
        if self.allocation_cutoff_time is not None:
            _exact_time(self.allocation_cutoff_time, "allocation_cutoff_time")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "method", AllocationMethod(self.method))
        object.__setattr__(self, "price_basis", AllocationPriceBasis(self.price_basis))
        object.__setattr__(
            self, "remainder_policy", AllocationRemainderPolicy(self.remainder_policy)
        )
        object.__setattr__(self, "quantity_increment", inc)
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))

    def allocate_parent_quantity(
        self,
        parent_quantity: Decimal | int | str,
        splits: Iterable[AllocationSplit],
    ) -> tuple[tuple[str, Decimal], ...]:
        """Allocate ``parent_quantity`` across child accounts using exact ``Decimal`` arithmetic."""
        if not self.allocation_permitted:
            raise ValueError("Allocation is not permitted under this convention")
        total = _decimal(parent_quantity, "parent_quantity")
        if total <= 0:
            raise ValueError("parent_quantity must be positive")
        split_list = tuple(splits)
        if not split_list:
            raise ValueError("splits must contain at least one AllocationSplit")
        if any(not isinstance(s, AllocationSplit) for s in split_list):
            raise TypeError("splits must contain AllocationSplit instances")

        if self.method is AllocationMethod.EXACT_QUANTITY:
            allocs: list[tuple[str, Decimal]] = []
            running = Decimal("0")
            for sp in split_list:
                if sp.quantity is None:
                    raise ValueError("EXACT_QUANTITY allocation requires split.quantity")
                if (sp.quantity % self.quantity_increment) != 0:
                    raise ValueError(
                        f"split quantity {sp.quantity} violates quantity_increment {self.quantity_increment}"
                    )
                allocs.append((sp.child_account_id, sp.quantity))
                running += sp.quantity
            if running != total:
                raise ValueError(
                    f"Exact allocation quantities sum to {running}, expected {total}"
                )
            return tuple(allocs)

        # Weight-based allocation (PRO_RATA / PERCENTAGE / AVERAGE_PRICE / etc.)
        weights: list[Decimal] = []
        for sp in split_list:
            if sp.weight is None:
                raise ValueError(f"{self.method.value} allocation requires split.weight")
            weights.append(sp.weight)
        weight_sum = sum(weights, Decimal("0"))
        if self.method is AllocationMethod.PERCENTAGE and weight_sum != Decimal("1"):
            raise ValueError(f"PERCENTAGE allocation weights must sum to 1, got {weight_sum}")

        inc = self.quantity_increment
        raw_allocs: list[Decimal] = []
        for w in weights:
            exact_share = (total * w) / weight_sum
            steps = (exact_share / inc).to_integral_value(rounding=ROUND_DOWN)
            raw_allocs.append(steps * inc)

        allocated_sum = sum(raw_allocs, Decimal("0"))
        remainder = total - allocated_sum
        if remainder != 0:
            if self.remainder_policy is AllocationRemainderPolicy.REJECT_REMAINDER:
                raise ValueError(
                    f"Allocation produced non-zero remainder {remainder} under REJECT_REMAINDER"
                )
            if self.remainder_policy is AllocationRemainderPolicy.LAST_CHILD:
                raw_allocs[-1] += remainder
            elif self.remainder_policy is AllocationRemainderPolicy.LARGEST_CHILD:
                idx = max(range(len(weights)), key=lambda i: weights[i])
                raw_allocs[idx] += remainder
            # PARENT_RETAINS intentionally leaves remainder unallocated to children

        return tuple(
            (sp.child_account_id, qty) for sp, qty in zip(split_list, raw_allocs, strict=True)
        )
