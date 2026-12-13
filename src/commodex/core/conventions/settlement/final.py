"""Final settlement conventions modelled independently of interim settlement.

A :class:`FinalSettlementConvention` declaratively specifies which discharge
obligations are required at final settlement (monetary payment, final
variation, physical delivery, delivery invoice payment, futures position
creation, or instrument-specific redemption). Instrument-specific payoff
mathematics belongs in the instruments or payoff infrastructure and supplies
the concrete obligations to be validated and assembled against these
conventions.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ..types import (
    ConventionId,
    ConventionMetadata,
    ConventionVersion,
    EffectivePeriod,
)
from .cash import PositionSide
from .enums import SettlementEvent, SettlementMethod
from .types import (
    CashObligation,
    PhysicalObligation,
    SettlementAdjustment,
    SettlementContext,
    SettlementConvention,
    SettlementCurrencyRule,
    SettlementElection,
    SettlementInstruction,
    SettlementObligation,
    SettlementPriceRule,
    SettlementQuantityRule,
    SettlementReference,
    SettlementResult,
)

__all__ = [
    "FinalObligationKind",
    "FinalSettlementConvention",
    "FinalSettlementInstrument",
    "FinalSettlementMechanism",
    "RequiredObligationSpec",
    "assemble_final_settlement",
    "default_final_settlement_convention",
    "futures_position_instruction",
    "validate_final_obligations",
]

_INTERIM_EVENTS = frozenset(
    {
        SettlementEvent.DAILY_VARIATION,
        SettlementEvent.INTRADAY_VARIATION,
        SettlementEvent.PROVISIONAL_SETTLEMENT,
        SettlementEvent.PREMIUM_SETTLEMENT,
    }
)

_PURE_CASH_METHODS = frozenset(
    {
        SettlementMethod.CASH,
        SettlementMethod.NET_CASH,
        SettlementMethod.GROSS_CASH,
    }
)


class FinalSettlementInstrument(StrEnum):
    """Canonical instrument archetypes with distinct final settlement conventions."""

    CASH_SETTLED_FUTURE = "cash_settled_future"
    PHYSICAL_FUTURE = "physical_future"
    COMMODITY_SWAP = "commodity_swap"
    AVERAGE_PRICE_OPTION = "average_price_option"
    FUTURES_OPTION = "futures_option"
    PHYSICAL_FORWARD = "physical_forward"
    BASIS_SWAP = "basis_swap"
    COMMODITY_LINKED_NOTE = "commodity_linked_note"


class FinalSettlementMechanism(StrEnum):
    """Contractual mechanism governing final discharge of an instrument."""

    FINAL_VARIATION = "final_variation"
    """Final variation against the settlement reference."""

    PHYSICAL_DELIVERY_AND_PAYMENT = "physical_delivery_and_payment"
    """Delivery obligation and associated financial obligation."""

    CONTRACTUAL_CASH_PAYMENT = "contractual_cash_payment"
    """Final contractual monetary payment."""

    AVERAGE_PRICE_PAYOFF = "average_price_payoff"
    """Payoff based on the applicable average reference."""

    CASH_OR_FUTURES_POSITION = "cash_or_futures_position"
    """Cash payoff or creation of an underlying futures position."""

    BASIS_DIFFERENTIAL = "basis_differential"
    """Difference between applicable reference indices."""

    REDEMPTION_CALCULATION = "redemption_calculation"
    """Instrument-specific redemption calculation."""


class FinalObligationKind(StrEnum):
    """Category of obligation required by a final settlement convention."""

    CASH_PAYMENT = "cash_payment"
    FINAL_VARIATION = "final_variation"
    PHYSICAL_DELIVERY = "physical_delivery"
    INVOICE_PAYMENT = "invoice_payment"
    FUTURES_POSITION_CREATION = "futures_position_creation"
    REDEMPTION_PAYMENT = "redemption_payment"


_CASH_OBLIGATION_KINDS = frozenset(
    {
        FinalObligationKind.CASH_PAYMENT,
        FinalObligationKind.FINAL_VARIATION,
        FinalObligationKind.INVOICE_PAYMENT,
    }
)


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


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class RequiredObligationSpec:
    """Declarative specification of one obligation required for final discharge.

    Multiple specs sharing a ``choice_group`` express mutually exclusive
    discharge alternatives (for example, a futures option discharging by either
    cash payoff or creation of a futures position). Set ``conditional=True``
    when the obligation arises only upon exercise or non-zero payoff.
    """

    kind: FinalObligationKind | str
    role: str
    required: bool = True
    conditional: bool = False
    choice_group: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", FinalObligationKind(self.kind))
        object.__setattr__(self, "role", _text(self.role, "role"))
        _exact_bool(self.required, "required")
        _exact_bool(self.conditional, "conditional")
        object.__setattr__(self, "choice_group", _opt_text(self.choice_group, "choice_group"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class FinalSettlementConvention:
    """Final settlement convention independent of interim/daily settlement.

    Defines the final discharge mechanism and the exact set of obligations
    required to discharge the instrument, leaving payoff calculation to the
    instrument or payoff layer.
    """

    convention_id: ConventionId | str
    version: ConventionVersion | str
    instrument_type: FinalSettlementInstrument | str
    mechanism: FinalSettlementMechanism | str
    method: SettlementMethod | str
    required_obligations: Iterable[RequiredObligationSpec]
    event: SettlementEvent | str = SettlementEvent.FINAL_SETTLEMENT
    requires_prior_variation_reference: bool = False
    delegates_payoff_to_instrument: bool = True
    price_rule: SettlementPriceRule | None = None
    quantity_rule: SettlementQuantityRule | None = None
    currency_rule: SettlementCurrencyRule | None = None
    calendar_id: str | None = None
    settlement_lag_days: int = 0
    allow_provisional: bool = False
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        if isinstance(self.instrument_type, FinalSettlementInstrument):
            instrument = self.instrument_type
        else:
            raw_inst = _text(self.instrument_type, "instrument_type")
            try:
                instrument = FinalSettlementInstrument(raw_inst)
            except ValueError:
                instrument = raw_inst
        object.__setattr__(self, "instrument_type", instrument)
        object.__setattr__(self, "mechanism", FinalSettlementMechanism(self.mechanism))
        object.__setattr__(self, "method", SettlementMethod(self.method))

        resolved_event = SettlementEvent(self.event)
        if resolved_event in _INTERIM_EVENTS:
            raise ValueError(
                f"FinalSettlementConvention cannot use interim event {resolved_event.value!r}"
            )
        object.__setattr__(self, "event", resolved_event)

        specs = tuple(self.required_obligations)
        if not specs:
            raise ValueError("FinalSettlementConvention must define at least one required obligation")
        if not all(isinstance(spec, RequiredObligationSpec) for spec in specs):
            raise TypeError("required_obligations must contain RequiredObligationSpec instances")
        seen_roles: set[str] = set()
        for spec in specs:
            if spec.role in seen_roles:
                raise ValueError(f"Duplicate obligation role {spec.role!r}")
            seen_roles.add(spec.role)
        object.__setattr__(self, "required_obligations", specs)

        _exact_bool(self.requires_prior_variation_reference, "requires_prior_variation_reference")
        _exact_bool(self.delegates_payoff_to_instrument, "delegates_payoff_to_instrument")
        if self.price_rule is not None and not isinstance(self.price_rule, SettlementPriceRule):
            raise TypeError("price_rule must be a SettlementPriceRule")
        if self.quantity_rule is not None and not isinstance(
            self.quantity_rule, SettlementQuantityRule
        ):
            raise TypeError("quantity_rule must be a SettlementQuantityRule")
        if self.currency_rule is not None and not isinstance(
            self.currency_rule, SettlementCurrencyRule
        ):
            raise TypeError("currency_rule must be a SettlementCurrencyRule")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        _exact_int(self.settlement_lag_days, "settlement_lag_days", allow_negative=False)
        _exact_bool(self.allow_provisional, "allow_provisional")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> SettlementReference:
        """Return the versioned :class:`SettlementReference` for this convention."""
        return SettlementReference(self.convention_id, self.version)

    @property
    def choice_groups(self) -> frozenset[str]:
        """Return all mutually exclusive obligation choice group names."""
        return frozenset(
            spec.choice_group
            for spec in self.required_obligations
            if spec.choice_group is not None
        )

    @property
    def requires_physical_delivery(self) -> bool:
        """Return ``True`` if unconditional physical delivery is required."""
        return any(
            spec.kind is FinalObligationKind.PHYSICAL_DELIVERY
            and spec.required
            and spec.choice_group is None
            for spec in self.required_obligations
        )

    @property
    def requires_cash_obligation(self) -> bool:
        """Return ``True`` if an unconditional cash/invoice/variation obligation is required."""
        return any(
            spec.kind in _CASH_OBLIGATION_KINDS and spec.required and spec.choice_group is None
            for spec in self.required_obligations
        )

    @property
    def supports_futures_position_creation(self) -> bool:
        """Return ``True`` if discharge can create an underlying futures position."""
        return any(
            spec.kind is FinalObligationKind.FUTURES_POSITION_CREATION
            for spec in self.required_obligations
        )

    def to_settlement_convention(self) -> SettlementConvention:
        """Project to a core :class:`SettlementConvention` for registry interoperability."""
        inst_value = (
            self.instrument_type.value
            if isinstance(self.instrument_type, FinalSettlementInstrument)
            else self.instrument_type
        )
        merged_params: dict[str, object] = dict(self.parameters)
        merged_params.update(
            {
                "instrument_type": inst_value,
                "final_mechanism": self.mechanism.value,
                "requires_prior_variation_reference": self.requires_prior_variation_reference,
                "delegates_payoff_to_instrument": self.delegates_payoff_to_instrument,
                "required_obligation_kinds": tuple(
                    spec.kind.value for spec in self.required_obligations
                ),
            }
        )
        return SettlementConvention(
            convention_id=self.convention_id,
            version=self.version,
            method=self.method,
            event=self.event,
            price_rule=self.price_rule,
            quantity_rule=self.quantity_rule,
            currency_rule=self.currency_rule,
            calendar_id=self.calendar_id,
            settlement_lag_days=self.settlement_lag_days,
            allow_netting=False,
            allow_provisional=self.allow_provisional,
            effective_period=self.effective_period,
            metadata=self.metadata,
            parameters=merged_params,
        )


def default_final_settlement_convention(
    instrument_type: FinalSettlementInstrument | str,
    *,
    convention_id: ConventionId | str | None = None,
    version: ConventionVersion | str = "1",
    method: SettlementMethod | str | None = None,
    price_rule: SettlementPriceRule | None = None,
    quantity_rule: SettlementQuantityRule | None = None,
    currency_rule: SettlementCurrencyRule | None = None,
    calendar_id: str | None = None,
    settlement_lag_days: int = 0,
    allow_provisional: bool = False,
    effective_period: EffectivePeriod = EffectivePeriod(),
    metadata: ConventionMetadata = ConventionMetadata(),
    parameters: Mapping[str, object] | None = None,
) -> FinalSettlementConvention:
    """Build a canonical :class:`FinalSettlementConvention` for a supported instrument archetype."""
    inst = FinalSettlementInstrument(instrument_type)
    conv_id = convention_id if convention_id is not None else f"FINAL-{inst.value.upper()}"
    params = {} if parameters is None else parameters

    if inst is FinalSettlementInstrument.CASH_SETTLED_FUTURE:
        return FinalSettlementConvention(
            convention_id=conv_id,
            version=version,
            instrument_type=inst,
            mechanism=FinalSettlementMechanism.FINAL_VARIATION,
            method=SettlementMethod.CASH if method is None else method,
            required_obligations=(
                RequiredObligationSpec(
                    kind=FinalObligationKind.FINAL_VARIATION,
                    role="final_variation",
                    conditional=True,
                    description="Final variation settlement against the last settled reference",
                ),
            ),
            requires_prior_variation_reference=True,
            price_rule=price_rule,
            quantity_rule=quantity_rule,
            currency_rule=currency_rule,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            allow_provisional=allow_provisional,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if inst is FinalSettlementInstrument.PHYSICAL_FUTURE:
        return FinalSettlementConvention(
            convention_id=conv_id,
            version=version,
            instrument_type=inst,
            mechanism=FinalSettlementMechanism.PHYSICAL_DELIVERY_AND_PAYMENT,
            method=SettlementMethod.PHYSICAL if method is None else method,
            required_obligations=(
                RequiredObligationSpec(
                    kind=FinalObligationKind.PHYSICAL_DELIVERY,
                    role="commodity_delivery",
                    description="Delivery obligation for the underlying commodity",
                ),
                RequiredObligationSpec(
                    kind=FinalObligationKind.INVOICE_PAYMENT,
                    role="delivery_payment",
                    description="Associated financial settlement obligation for delivered quantity",
                ),
            ),
            requires_prior_variation_reference=True,
            price_rule=price_rule,
            quantity_rule=quantity_rule,
            currency_rule=currency_rule,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            allow_provisional=allow_provisional,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if inst is FinalSettlementInstrument.COMMODITY_SWAP:
        return FinalSettlementConvention(
            convention_id=conv_id,
            version=version,
            instrument_type=inst,
            mechanism=FinalSettlementMechanism.CONTRACTUAL_CASH_PAYMENT,
            method=SettlementMethod.CASH if method is None else method,
            required_obligations=(
                RequiredObligationSpec(
                    kind=FinalObligationKind.CASH_PAYMENT,
                    role="final_swap_payment",
                    conditional=True,
                    description="Final contractual cash payment",
                ),
            ),
            requires_prior_variation_reference=False,
            price_rule=price_rule,
            quantity_rule=quantity_rule,
            currency_rule=currency_rule,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            allow_provisional=allow_provisional,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if inst is FinalSettlementInstrument.AVERAGE_PRICE_OPTION:
        return FinalSettlementConvention(
            convention_id=conv_id,
            version=version,
            instrument_type=inst,
            mechanism=FinalSettlementMechanism.AVERAGE_PRICE_PAYOFF,
            method=SettlementMethod.CASH if method is None else method,
            required_obligations=(
                RequiredObligationSpec(
                    kind=FinalObligationKind.CASH_PAYMENT,
                    role="average_price_payoff",
                    conditional=True,
                    description="Cash payoff based on the applicable average price",
                ),
            ),
            requires_prior_variation_reference=False,
            price_rule=price_rule,
            quantity_rule=quantity_rule,
            currency_rule=currency_rule,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            allow_provisional=allow_provisional,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if inst is FinalSettlementInstrument.FUTURES_OPTION:
        return FinalSettlementConvention(
            convention_id=conv_id,
            version=version,
            instrument_type=inst,
            mechanism=FinalSettlementMechanism.CASH_OR_FUTURES_POSITION,
            method=SettlementMethod.OPTIONAL if method is None else method,
            required_obligations=(
                RequiredObligationSpec(
                    kind=FinalObligationKind.CASH_PAYMENT,
                    role="option_cash_payoff",
                    conditional=True,
                    choice_group="futures_option_discharge",
                    description="Cash settlement payoff upon exercise",
                ),
                RequiredObligationSpec(
                    kind=FinalObligationKind.FUTURES_POSITION_CREATION,
                    role="futures_position_creation",
                    conditional=True,
                    choice_group="futures_option_discharge",
                    description="Creation of the underlying futures position upon exercise",
                ),
            ),
            requires_prior_variation_reference=False,
            price_rule=price_rule,
            quantity_rule=quantity_rule,
            currency_rule=currency_rule,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            allow_provisional=allow_provisional,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if inst is FinalSettlementInstrument.PHYSICAL_FORWARD:
        return FinalSettlementConvention(
            convention_id=conv_id,
            version=version,
            instrument_type=inst,
            mechanism=FinalSettlementMechanism.PHYSICAL_DELIVERY_AND_PAYMENT,
            method=SettlementMethod.PHYSICAL if method is None else method,
            required_obligations=(
                RequiredObligationSpec(
                    kind=FinalObligationKind.PHYSICAL_DELIVERY,
                    role="commodity_delivery",
                    description="Physical delivery of the contracted commodity",
                ),
                RequiredObligationSpec(
                    kind=FinalObligationKind.INVOICE_PAYMENT,
                    role="contractual_payment",
                    description="Contractual monetary payment for the physical delivery",
                ),
            ),
            requires_prior_variation_reference=False,
            price_rule=price_rule,
            quantity_rule=quantity_rule,
            currency_rule=currency_rule,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            allow_provisional=allow_provisional,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    if inst is FinalSettlementInstrument.BASIS_SWAP:
        return FinalSettlementConvention(
            convention_id=conv_id,
            version=version,
            instrument_type=inst,
            mechanism=FinalSettlementMechanism.BASIS_DIFFERENTIAL,
            method=SettlementMethod.CASH if method is None else method,
            required_obligations=(
                RequiredObligationSpec(
                    kind=FinalObligationKind.CASH_PAYMENT,
                    role="basis_differential_payment",
                    conditional=True,
                    description="Cash settlement of the difference between reference indices",
                ),
            ),
            requires_prior_variation_reference=False,
            price_rule=price_rule,
            quantity_rule=quantity_rule,
            currency_rule=currency_rule,
            calendar_id=calendar_id,
            settlement_lag_days=settlement_lag_days,
            allow_provisional=allow_provisional,
            effective_period=effective_period,
            metadata=metadata,
            parameters=params,
        )

    # FinalSettlementInstrument.COMMODITY_LINKED_NOTE
    return FinalSettlementConvention(
        convention_id=conv_id,
        version=version,
        instrument_type=inst,
        mechanism=FinalSettlementMechanism.REDEMPTION_CALCULATION,
        method=SettlementMethod.CASH if method is None else method,
        required_obligations=(
            RequiredObligationSpec(
                kind=FinalObligationKind.REDEMPTION_PAYMENT,
                role="note_redemption",
                description="Instrument-specific redemption obligation at maturity",
            ),
        ),
        requires_prior_variation_reference=False,
        price_rule=price_rule,
        quantity_rule=quantity_rule,
        currency_rule=currency_rule,
        calendar_id=calendar_id,
        settlement_lag_days=settlement_lag_days,
        allow_provisional=allow_provisional,
        effective_period=effective_period,
        metadata=metadata,
        parameters=params,
    )


def futures_position_instruction(
    *,
    instruction_id: str,
    obligation_id: str,
    contract_id: str,
    underlying_contract_id: str,
    side: PositionSide | str,
    contracts: Decimal | int,
    strike_price: Decimal | int,
    due_date: date,
    payer_id: str,
    receiver_id: str,
    convention_id: ConventionId | str,
    reference_version: ConventionVersion | str,
    event: SettlementEvent | str = SettlementEvent.EXERCISE_SETTLEMENT,
    currency: str | None = None,
    parameters: Mapping[str, object] | None = None,
) -> SettlementInstruction:
    """Create a discharge instruction representing futures position creation (e.g. option exercise)."""
    pos_side = PositionSide(side)
    qty = _decimal(contracts, "contracts", allow_negative=False, allow_zero=False)
    strike = _decimal(strike_price, "strike_price")
    extra: dict[str, object] = {} if parameters is None else dict(parameters)
    extra.update(
        {
            "obligation_kind": FinalObligationKind.FUTURES_POSITION_CREATION.value,
            "underlying_contract_id": _text(underlying_contract_id, "underlying_contract_id"),
            "position_side": pos_side.value,
            "contracts": qty,
            "strike_price": strike,
        }
    )
    return SettlementInstruction(
        instruction_id=instruction_id,
        obligation_id=obligation_id,
        contract_id=contract_id,
        method=SettlementMethod.IN_KIND,
        event=event,
        due_date=due_date,
        payer_id=payer_id,
        receiver_id=receiver_id,
        convention_id=convention_id,
        reference_version=reference_version,
        currency=currency,
        parameters=extra,
    )


def _is_futures_creation_instruction(instruction: SettlementInstruction) -> bool:
    return (
        instruction.parameters.get("obligation_kind")
        == FinalObligationKind.FUTURES_POSITION_CREATION.value
    )


def _spec_satisfied(
    spec: RequiredObligationSpec,
    *,
    has_cash: bool,
    has_physical: bool,
    has_futures_creation: bool,
    effective_method: SettlementMethod,
) -> bool:
    if spec.kind in _CASH_OBLIGATION_KINDS:
        return has_cash
    if spec.kind is FinalObligationKind.PHYSICAL_DELIVERY:
        return has_physical
    if spec.kind is FinalObligationKind.FUTURES_POSITION_CREATION:
        return has_futures_creation
    if spec.kind is FinalObligationKind.REDEMPTION_PAYMENT:
        if effective_method in _PURE_CASH_METHODS:
            return has_cash
        if effective_method in {
            SettlementMethod.PHYSICAL,
            SettlementMethod.NET_PHYSICAL,
            SettlementMethod.GROSS_PHYSICAL,
        }:
            return has_physical
        return has_cash or has_physical
    return False


def validate_final_obligations(
    convention: FinalSettlementConvention,
    *,
    obligations: Iterable[SettlementObligation] = (),
    instructions: Iterable[SettlementInstruction] = (),
    election: SettlementElection | None = None,
    exercised: bool = True,
) -> None:
    """Validate that supplied obligations and instructions satisfy a final settlement convention."""
    if not isinstance(convention, FinalSettlementConvention):
        raise TypeError("convention must be a FinalSettlementConvention")
    _exact_bool(exercised, "exercised")
    if election is not None and not isinstance(election, SettlementElection):
        raise TypeError("election must be a SettlementElection")

    ob_tuple = tuple(obligations)
    if not all(isinstance(ob, SettlementObligation) for ob in ob_tuple):
        raise TypeError("obligations must contain SettlementObligation instances")
    inst_tuple = tuple(instructions)
    if not all(isinstance(inst, SettlementInstruction) for inst in inst_tuple):
        raise TypeError("instructions must contain SettlementInstruction instances")

    if convention.method is SettlementMethod.OPTIONAL and exercised and election is None:
        raise ValueError(
            "FinalSettlementConvention with method='optional' requires a SettlementElection"
        )
    effective_method = (
        cast(SettlementMethod, election.elected_method)
        if election is not None
        else cast(SettlementMethod, convention.method)
    )

    has_cash = any(isinstance(ob, CashObligation) for ob in ob_tuple)
    has_physical = any(isinstance(ob, PhysicalObligation) for ob in ob_tuple)
    has_futures_creation = any(_is_futures_creation_instruction(inst) for inst in inst_tuple)

    if effective_method in _PURE_CASH_METHODS and has_physical:
        raise ValueError(
            f"PhysicalObligation is not permitted under cash-only method {effective_method.value!r}"
        )

    grouped: dict[str, list[RequiredObligationSpec]] = {}
    for spec in convention.required_obligations:
        if spec.choice_group is not None:
            grouped.setdefault(spec.choice_group, []).append(spec)
            continue
        if not spec.required:
            continue
        if spec.conditional and not exercised:
            continue
        if not _spec_satisfied(
            spec,
            has_cash=has_cash,
            has_physical=has_physical,
            has_futures_creation=has_futures_creation,
            effective_method=effective_method,
        ):
            raise ValueError(
                f"Missing required final settlement obligation {spec.role!r} ({spec.kind.value})"
            )

    for group_name, specs in grouped.items():
        if all(spec.conditional for spec in specs) and not exercised:
            continue
        satisfied = [
            spec
            for spec in specs
            if _spec_satisfied(
                spec,
                has_cash=has_cash,
                has_physical=has_physical,
                has_futures_creation=has_futures_creation,
                effective_method=effective_method,
            )
        ]
        if len(satisfied) != 1:
            choices = ", ".join(spec.kind.value for spec in specs)
            raise ValueError(
                f"Choice group {group_name!r} requires exactly one of [{choices}], "
                f"found {len(satisfied)}"
            )


def assemble_final_settlement(
    convention: FinalSettlementConvention,
    *,
    settlement_date: date,
    obligations: Iterable[SettlementObligation] = (),
    instructions: Iterable[SettlementInstruction] = (),
    adjustments: Iterable[SettlementAdjustment] = (),
    election: SettlementElection | None = None,
    context: SettlementContext | None = None,
    exercised: bool = True,
    is_provisional: bool = False,
    metadata: Mapping[str, object] | None = None,
) -> SettlementResult:
    """Validate instrument-supplied discharge obligations and assemble a :class:`SettlementResult`."""
    if not isinstance(convention, FinalSettlementConvention):
        raise TypeError("convention must be a FinalSettlementConvention")
    if context is not None and not isinstance(context, SettlementContext):
        raise TypeError("context must be a SettlementContext")
    due = _exact_date(settlement_date, "settlement_date")
    _exact_bool(is_provisional, "is_provisional")
    if is_provisional and not convention.allow_provisional:
        raise ValueError("FinalSettlementConvention does not permit provisional settlement")

    ob_tuple = tuple(obligations)
    inst_tuple = tuple(instructions)
    adj_tuple = tuple(adjustments)

    validate_final_obligations(
        convention,
        obligations=ob_tuple,
        instructions=inst_tuple,
        election=election,
        exercised=exercised,
    )

    resolved_method = (
        election.elected_method if election is not None else convention.method
    )
    inst_label = (
        convention.instrument_type.value
        if isinstance(convention.instrument_type, FinalSettlementInstrument)
        else convention.instrument_type
    )
    meta: dict[str, object] = {} if metadata is None else dict(metadata)
    meta.update(
        {
            "instrument_type": inst_label,
            "final_mechanism": convention.mechanism.value,
            "requires_prior_variation_reference": convention.requires_prior_variation_reference,
            "exercised": exercised,
        }
    )

    return SettlementResult(
        convention_id=convention.convention_id,
        reference_version=convention.version,
        event=convention.event,
        method=resolved_method,
        settlement_date=due,
        obligations=ob_tuple,
        adjustments=adj_tuple,
        instructions=inst_tuple,
        election=election,
        is_provisional=is_provisional,
        settlement_period=context.settlement_period if context is not None else None,
        metadata=meta,
    )
