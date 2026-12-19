"""Unit tests for commodex.instruments.payoffs.base."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from commodex.instruments.observables.requirements import create_requirement
from commodex.instruments.observables.types import ObservationKey
from commodex.instruments.payoffs.base import (
    BasePayoff,
    CompositePayoff,
    ConditionalPayoff,
    ContingentPayoff,
    CustomPayoff,
    EntitlementPayoff,
    LinearPayoff,
    MultiAssetPayoff,
    NonLinearPayoff,
    PathDependentPayoff,
    PayoffCapability,
    PayoffProtocol,
    PeriodicPayoff,
    PhysicalPayoff,
    QuantityPayoff,
    ScalarPayoff,
    StateDependentPayoff,
    TerminalPayoff,
    get_payoff_capabilities,
    has_payoff_capability,
    validate_payoff_protocol,
    verify_deterministic_evaluation,
)


@dataclass(frozen=True, kw_only=True)
class _SyntheticForwardPayoff(BasePayoff):
    """Composable linear terminal scalar payoff declaring capabilities instead of deep inheritance."""

    CAPABILITIES = frozenset(
        {
            PayoffCapability.SCALAR,
            PayoffCapability.LINEAR,
            PayoffCapability.TERMINAL,
        }
    )

    strike: Decimal
    quantity: Decimal
    observable_id: str

    def get_requirements(self):
        return (
            create_requirement(
                requirement_id=f"{self.payoff_id}:terminal",
                observable_reference=self.observable_id,
                observation_key=ObservationKey(observation_date=date(2027, 12, 31)),
            ),
        )

    def evaluate(self, context: Any) -> Decimal:
        spot = context[self.observable_id]
        return (spot - self.strike) * self.quantity


def test_all_sixteen_abstractions_and_composable_capability_markers() -> None:
    fwd = _SyntheticForwardPayoff(
        payoff_id="payoff.crude.fwd.dec27",
        strike=Decimal("75.00"),
        quantity=Decimal("1000"),
        observable_id="PRICE.CRUDE.DEC27",
    )
    fwd.validate()
    validate_payoff_protocol(fwd)

    # Structural protocol + capability-backed isinstance checks without inheriting from LinearPayoff/ScalarPayoff/TerminalPayoff
    assert isinstance(fwd, BasePayoff)
    assert isinstance(fwd, PayoffProtocol)
    assert isinstance(fwd, ScalarPayoff)
    assert isinstance(fwd, LinearPayoff)
    assert isinstance(fwd, TerminalPayoff)
    assert not isinstance(fwd, NonLinearPayoff)
    assert not isinstance(fwd, PathDependentPayoff)
    assert not isinstance(fwd, StateDependentPayoff)

    assert has_payoff_capability(fwd, PayoffCapability.LINEAR)
    assert get_payoff_capabilities(fwd) == frozenset(
        {PayoffCapability.SCALAR, PayoffCapability.LINEAR, PayoffCapability.TERMINAL}
    )

    # Verify all remaining marker classes work via instance capabilities without inheritance
    all_marker_pairs = (
        (ScalarPayoff, PayoffCapability.SCALAR),
        (LinearPayoff, PayoffCapability.LINEAR),
        (NonLinearPayoff, PayoffCapability.NON_LINEAR),
        (TerminalPayoff, PayoffCapability.TERMINAL),
        (PeriodicPayoff, PayoffCapability.PERIODIC),
        (PathDependentPayoff, PayoffCapability.PATH_DEPENDENT),
        (StateDependentPayoff, PayoffCapability.STATE_DEPENDENT),
        (ConditionalPayoff, PayoffCapability.CONDITIONAL),
        (ContingentPayoff, PayoffCapability.CONTINGENT),
        (CompositePayoff, PayoffCapability.COMPOSITE),
        (MultiAssetPayoff, PayoffCapability.MULTI_ASSET),
        (PhysicalPayoff, PayoffCapability.PHYSICAL),
        (QuantityPayoff, PayoffCapability.QUANTITY),
        (EntitlementPayoff, PayoffCapability.ENTITLEMENT),
    )
    for marker_cls, cap in all_marker_pairs:
        custom = CustomPayoff(
            payoff_id=f"custom.{cap.value}",
            implementation_id="test.impl.v1",
            evaluator=lambda ctx: Decimal("0"),
            capabilities=frozenset({cap}),
        )
        assert isinstance(custom, marker_cls)
        assert isinstance(custom, CustomPayoff)


def test_determinism_fingerprinting_immutability_and_validation_guards() -> None:
    fwd1 = _SyntheticForwardPayoff(
        payoff_id="payoff.fwd.1",
        strike=Decimal("75.00"),
        quantity=Decimal("1000"),
        observable_id="PRICE.CRUDE.DEC27",
    )
    fwd2 = _SyntheticForwardPayoff(
        payoff_id="payoff.fwd.1",
        strike=Decimal("75.0"),  # numerically identical Decimal -> identical canonical fingerprint!
        quantity=Decimal("1000"),
        observable_id="PRICE.CRUDE.DEC27",
    )
    fwd_diff = _SyntheticForwardPayoff(
        payoff_id="payoff.fwd.1",
        strike=Decimal("76.00"),
        quantity=Decimal("1000"),
        observable_id="PRICE.CRUDE.DEC27",
    )

    assert fwd1.fingerprint() == fwd2.fingerprint()
    assert len(fwd1.fingerprint()) == 64
    assert fwd1.fingerprint() != fwd_diff.fingerprint()

    ctx = {"PRICE.CRUDE.DEC27": Decimal("80.25")}
    assert fwd1.evaluate(ctx) == Decimal("5250.00")
    assert verify_deterministic_evaluation(fwd1, ctx, runs=3) is True

    # Strict immutability
    with pytest.raises(FrozenInstanceError):
        fwd1.strike = Decimal("99")  # type: ignore[misc]

    # Contradictory LINEAR + NON_LINEAR rejected by validate()
    bad_caps = CustomPayoff(
        payoff_id="bad.caps",
        implementation_id="test.v1",
        evaluator=lambda ctx: Decimal("0"),
        capabilities=frozenset({PayoffCapability.LINEAR, PayoffCapability.NON_LINEAR}),
    )
    with pytest.raises(ValueError, match="both LINEAR and NON_LINEAR"):
        bad_caps.validate()

    # Forbidden valuation/risk attributes rejected in metadata and subclass fields
    with pytest.raises(ValueError, match="forbidden in a payoff definition"):
        CustomPayoff(
            payoff_id="bad.meta",
            implementation_id="test.v1",
            evaluator=lambda ctx: Decimal("0"),
            metadata={"npv": Decimal("100")},
        )

    @dataclass(frozen=True, kw_only=True)
    class _ForbiddenFieldPayoff(BasePayoff):
        greeks: str = "delta"

        def evaluate(self, context: Any) -> Any:
            return Decimal("0")

    with pytest.raises(ValueError, match="forbidden valuation/risk field"):
        _ForbiddenFieldPayoff(payoff_id="bad.field")


def test_independent_structural_payoff_protocol_without_inheritance() -> None:
    class _StandaloneUserPayoff:
        def __init__(self) -> None:
            self.capabilities = frozenset({PayoffCapability.NON_LINEAR, PayoffCapability.CONTINGENT})

        @property
        def payoff_id(self) -> str:
            return "user.standalone.call"

        def get_requirements(self):
            return ()

        def get_dependencies(self):
            return ()

        def evaluate(self, context: Any) -> Decimal:
            return max(Decimal("0"), context["S"] - Decimal("100"))

        def validate(self) -> None:
            return None

        def fingerprint(self) -> str:
            return "user-standalone-v1"

    p = _StandaloneUserPayoff()
    assert isinstance(p, PayoffProtocol)
    assert isinstance(p, NonLinearPayoff)
    assert isinstance(p, ContingentPayoff)
    assert not isinstance(p, LinearPayoff)
    validate_payoff_protocol(p)
    assert verify_deterministic_evaluation(p, {"S": Decimal("112.50")}) is True
    assert p.evaluate({"S": Decimal("112.50")}) == Decimal("12.50")
