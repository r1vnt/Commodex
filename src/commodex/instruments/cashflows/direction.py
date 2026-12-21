"""Unambiguous payment-direction conventions, party-perspective signing, and negative-price reversal.

Core convention:
- Contractual obligations store non-negative magnitudes alongside explicit ``payer`` and
  ``receiver`` :class:`PartyReference` objects.
- Signed amounts are derived relative to a specified party: outflows (where the party is the
  ``payer``) are negative; inflows (where the party is the ``receiver``) are positive.
- Negative commodity prices or negative calculated commercial outcomes explicitly reverse the
  obligation direction (swapping ``payer`` and ``receiver``) rather than being rejected or
  producing inconsistent signed-amount / direction pairs.
"""

from __future__ import annotations

from . import exceptions as errors

from dataclasses import dataclass
from decimal import Decimal

from .enums import CashFlowDirection
from .money import Money, _exact_decimal, resolve_currency_unit
from .references import PartyReference

__all__ = (
    "CashFlowDirection",
    "DirectionalObligation",
    "sign_for_direction",
    "reverse_direction",
    "direction_from_signed_amount",
    "apply_direction",
    "direction_for_party",
    "signed_amount_for_party",
    "resolve_signed_obligation",
    "validate_signed_direction_consistency",
    "validate_party_direction_consistency",
)


def _party_id(party: PartyReference | str) -> str:
    if isinstance(party, PartyReference):
        return party.party_id
    if isinstance(party, str) and party.strip():
        return party.strip()
    raise TypeError(f"Expected PartyReference or non-empty party_id str (got {party!r})")


def _direction(value):
    try:
        return CashFlowDirection(value)
    except ValueError as exc:
        raise errors.InvalidCashFlowDirectionError("Invalid cashflow direction", field="direction") from exc


def sign_for_direction(direction: CashFlowDirection | str) -> Decimal:
    """Return ``+1`` for RECEIVE, ``-1`` for PAY, and ``0`` for NEUTRAL."""
    d = _direction(direction)
    return d.sign


def reverse_direction(direction: CashFlowDirection | str) -> CashFlowDirection:
    """Flip ``RECEIVE <-> PAY`` while preserving ``NEUTRAL``."""
    d = _direction(direction)
    return d.reversed()


def direction_from_signed_amount(signed_amount: Decimal | int | str) -> CashFlowDirection:
    """Derive canonical :class:`CashFlowDirection` from a signed monetary amount."""
    val = _exact_decimal(signed_amount, "signed_amount")
    if val > Decimal("0"):
        return CashFlowDirection.RECEIVE
    if val < Decimal("0"):
        return CashFlowDirection.PAY
    return CashFlowDirection.NEUTRAL


def apply_direction(magnitude: Decimal | int | str, direction: CashFlowDirection | str) -> Decimal:
    """Apply directional sign to a strictly non-negative magnitude."""
    mag = _exact_decimal(magnitude, "magnitude")
    if mag < Decimal("0"):
        raise errors.InvalidCashFlowDirectionError(f"magnitude must be >= 0 (got {mag}); do not pass a signed amount with a direction flag")
    return mag * sign_for_direction(direction)


def validate_signed_direction_consistency(
    signed_amount: Decimal | int | str,
    direction: CashFlowDirection | str,
    *,
    allow_zero_directional: bool = False,
) -> None:
    """Ensure a signed monetary value and an explicit direction flag do not contradict each other."""
    val = _exact_decimal(signed_amount, "signed_amount")
    d = _direction(direction)

    if val > Decimal("0") and d is not CashFlowDirection.RECEIVE:
        raise errors.InvalidCashFlowDirectionError(
            f"Inconsistent signed_amount ({val}) and direction ({d.value!r}): "
            "positive signed amounts must have direction=RECEIVE"
        )
    if val < Decimal("0") and d is not CashFlowDirection.PAY:
        raise errors.InvalidCashFlowDirectionError(
            f"Inconsistent signed_amount ({val}) and direction ({d.value!r}): "
            "negative signed amounts must have direction=PAY"
        )
    if val == Decimal("0") and not allow_zero_directional and d is not CashFlowDirection.NEUTRAL:
        raise errors.InvalidCashFlowDirectionError(
            f"Inconsistent signed_amount (0) and direction ({d.value!r}): "
            "zero signed amounts must have direction=NEUTRAL unless allow_zero_directional=True"
        )


def direction_for_party(
    perspective_party: PartyReference | str,
    *,
    payer: PartyReference,
    receiver: PartyReference,
    magnitude: Decimal | int | str | None = None,
) -> CashFlowDirection:
    """Derive payment direction from the perspective of ``perspective_party``.

    - If ``perspective_party`` is the ``payer`` -> ``CashFlowDirection.PAY`` (negative).
    - If ``perspective_party`` is the ``receiver`` -> ``CashFlowDirection.RECEIVE`` (positive).
    - If ``magnitude == 0`` and ``perspective_party`` is a participant -> ``CashFlowDirection.NEUTRAL``.
    """
    if not isinstance(payer, PartyReference) or not isinstance(receiver, PartyReference):
        raise TypeError("payer and receiver must be PartyReference instances")
    pid = _party_id(perspective_party)
    mag = None if magnitude is None else _exact_decimal(magnitude, "magnitude")
    if mag is not None and mag < Decimal("0"):
        raise errors.InvalidCashFlowDirectionError(f"magnitude must be >= 0 (got {mag})")

    if payer.party_id == receiver.party_id:
        if mag is not None and mag > Decimal("0"):
            raise errors.InvalidCashFlowDirectionError(
                f"payer and receiver cannot both be {payer.party_id!r} for a non-zero obligation ({mag})"
            )
        if pid == payer.party_id:
            return CashFlowDirection.NEUTRAL
        raise errors.InvalidCashFlowDirectionError(f"Party {pid!r} is neither payer nor receiver ({payer.party_id!r})")

    if pid != payer.party_id and pid != receiver.party_id:
        raise errors.InvalidCashFlowDirectionError(
            f"Party {pid!r} is neither payer ({payer.party_id!r}) nor receiver ({receiver.party_id!r})"
        )
    if mag is not None and mag == Decimal("0"):
        return CashFlowDirection.NEUTRAL
    return CashFlowDirection.PAY if pid == payer.party_id else CashFlowDirection.RECEIVE


def signed_amount_for_party(
    magnitude: Decimal | int | str,
    perspective_party: PartyReference | str,
    *,
    payer: PartyReference,
    receiver: PartyReference,
) -> Decimal:
    """Derive signed monetary value (negative for payer, positive for receiver) for ``perspective_party``."""
    mag = _exact_decimal(magnitude, "magnitude")
    if mag < Decimal("0"):
        raise errors.InvalidCashFlowDirectionError(f"magnitude must be >= 0 (got {mag})")
    d = direction_for_party(perspective_party, payer=payer, receiver=receiver, magnitude=mag)
    return mag * d.sign


def validate_party_direction_consistency(
    direction: CashFlowDirection | str,
    *,
    perspective_party: PartyReference | str,
    payer: PartyReference,
    receiver: PartyReference,
    magnitude: Decimal | int | str | None = None,
    allow_zero_directional: bool = True,
) -> None:
    """Validate that an explicit ``direction`` matches the ``payer``/``receiver`` roles of ``perspective_party``."""
    d = _direction(direction)
    mag = None if magnitude is None else _exact_decimal(magnitude, "magnitude")
    expected = direction_for_party(perspective_party, payer=payer, receiver=receiver, magnitude=mag)
    if mag == Decimal("0") and allow_zero_directional:
        return
    if d is not expected:
        raise errors.InvalidCashFlowDirectionError(
            f"Direction {d.value!r} conflicts with party {_party_id(perspective_party)!r} "
            f"(payer={payer.party_id!r}, receiver={receiver.party_id!r}; expected {expected.value!r})"
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class DirectionalObligation:
    """Canonical non-negative monetary obligation with explicit ``payer`` and ``receiver``.

    Handles negative commodity prices or negative calculated outcomes explicitly by reversing
    ``payer`` and ``receiver`` and recording ``reversed_by_negative_outcome=True``.
    """

    magnitude: Decimal
    currency: str
    payer: PartyReference
    receiver: PartyReference
    reversed_by_negative_outcome: bool = False

    def __post_init__(self) -> None:
        mag = _exact_decimal(self.magnitude, "DirectionalObligation.magnitude")
        if mag < Decimal("0"):
            raise errors.InvalidCashFlowDirectionError(
                f"DirectionalObligation.magnitude must be >= 0 (got {mag}); "
                "use DirectionalObligation.from_signed_calculation() to reverse payer/receiver on negative outcomes"
            )
        resolved = resolve_currency_unit(self.currency)
        if not isinstance(self.payer, PartyReference):
            raise TypeError("payer must be a PartyReference")
        if not isinstance(self.receiver, PartyReference):
            raise TypeError("receiver must be a PartyReference")
        if self.payer.party_id == self.receiver.party_id and mag > Decimal("0"):
            raise errors.InvalidCashFlowDirectionError(f"payer and receiver cannot both be {self.payer.party_id!r} for a non-zero obligation")
        if not isinstance(self.reversed_by_negative_outcome, bool):
            raise TypeError("reversed_by_negative_outcome must be a bool")

        object.__setattr__(self, "magnitude", mag)
        object.__setattr__(self, "currency", resolved.unit)

    @classmethod
    def from_signed_calculation(
        cls,
        signed_commercial_amount: Decimal | int | str,
        currency: str,
        *,
        nominal_payer: PartyReference,
        nominal_receiver: PartyReference,
    ) -> DirectionalObligation:
        """Construct a canonical non-negative obligation from a calculated signed commercial outcome.

        Example (negative electricity price):
        - Buyer nominally pays Seller (``nominal_payer=buyer, nominal_receiver=seller``).
        - Calculated invoice = ``100 MWh * (-25 EUR/MWh) = -2500 EUR``.
        - Result: ``magnitude=2500 EUR``, ``payer=seller``, ``receiver=buyer``,
          ``reversed_by_negative_outcome=True`` (Seller pays Buyer; Buyer's signed cashflow is ``+2500``).
        """
        val = _exact_decimal(signed_commercial_amount, "signed_commercial_amount")
        if not isinstance(nominal_payer, PartyReference) or not isinstance(nominal_receiver, PartyReference):
            raise TypeError("nominal_payer and nominal_receiver must be PartyReference instances")
        if val < Decimal("0"):
            return cls(
                magnitude=-val,
                currency=currency,
                payer=nominal_receiver,
                receiver=nominal_payer,
                reversed_by_negative_outcome=True,
            )
        return cls(
            magnitude=val,
            currency=currency,
            payer=nominal_payer,
            receiver=nominal_receiver,
            reversed_by_negative_outcome=False,
        )

    @classmethod
    def from_party_signed_amount(
        cls,
        signed_amount: Decimal | int | str,
        currency: str,
        *,
        perspective_party: PartyReference,
        counterparty: PartyReference,
    ) -> DirectionalObligation:
        """Construct a canonical obligation from a signed amount viewed from ``perspective_party``.

        - Positive signed amount -> ``counterparty`` pays ``perspective_party``.
        - Negative signed amount -> ``perspective_party`` pays ``counterparty``.
        """
        val = _exact_decimal(signed_amount, "signed_amount")
        if not isinstance(perspective_party, PartyReference) or not isinstance(counterparty, PartyReference):
            raise TypeError("perspective_party and counterparty must be PartyReference instances")
        if val < Decimal("0"):
            return cls(
                magnitude=-val,
                currency=currency,
                payer=perspective_party,
                receiver=counterparty,
                reversed_by_negative_outcome=False,
            )
        return cls(
            magnitude=val,
            currency=currency,
            payer=counterparty,
            receiver=perspective_party,
            reversed_by_negative_outcome=False,
        )

    def direction_for(self, party: PartyReference | str) -> CashFlowDirection:
        """Return ``PAY``, ``RECEIVE``, or ``NEUTRAL`` from ``party``'s perspective."""
        return direction_for_party(party, payer=self.payer, receiver=self.receiver, magnitude=self.magnitude)

    def signed_amount_for(self, party: PartyReference | str) -> Decimal:
        """Return signed ``Decimal`` amount relative to ``party`` (negative if paying, positive if receiving)."""
        return signed_amount_for_party(self.magnitude, party, payer=self.payer, receiver=self.receiver)

    def money_for(self, party: PartyReference | str) -> Money:
        """Return signed :class:`Money` relative to ``party``."""
        return Money(self.signed_amount_for(party), self.currency)

    def reversed(self) -> DirectionalObligation:
        """Return an equivalent obligation with ``payer`` and ``receiver`` swapped."""
        return DirectionalObligation(
            magnitude=self.magnitude,
            currency=self.currency,
            payer=self.receiver,
            receiver=self.payer,
            reversed_by_negative_outcome=not self.reversed_by_negative_outcome,
        )


def resolve_signed_obligation(
    signed_commercial_amount: Decimal | int | str,
    currency: str,
    *,
    nominal_payer: PartyReference,
    nominal_receiver: PartyReference,
) -> DirectionalObligation:
    """Functional alias for :meth:`DirectionalObligation.from_signed_calculation`."""
    return DirectionalObligation.from_signed_calculation(
        signed_commercial_amount,
        currency,
        nominal_payer=nominal_payer,
        nominal_receiver=nominal_receiver,
    )
