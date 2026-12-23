"""Convenient access to the shared infrastructure for one forward (section 24).

``Forward(contract)`` exposes the illustrative public API::

    forward.required_observables(context)
    forward.required_inputs(context)
    forward.generate_lifecycle(context)
    forward.generate_obligations(context)
    forward.generate_payoffs(context)
    forward.generate_cashflows(context)
    forward.generate_exposures(context)
    forward.resolve(context)

Every method resolves through the dependency-driven engine, so each output
uses the shared foundation: Core calendars for business days, the Payoffs
engine for expressions, Lifecycle event types, Cashflow records, and the
settlement builders. Nothing here implements a forward-specific version of
those. Pass ``inputs`` (a :class:`ResolutionInputs`) to supply evidence and
decisions; providers on the context fill what the inputs leave open.

The same methods are available directly on a forward contract, except that
``ForwardContract.resolve`` keeps its existing meaning (the single
contractual determination); use ``contract.resolution(context)`` there for
the full resolution.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..exceptions import ForwardValidationError
from ..results.diagnostics import Requirement, RequirementKind
from .cashflows import payment_projections
from .observables import observable_needs
from .payoffs import payoff_definitions

if TYPE_CHECKING:
    from ..resolution.engine import ForwardResolutionEngine, ResolutionInputs

_DATA = (RequirementKind.OBSERVATION, RequirementKind.FX_FIXING)


class Forward:
    """A forward contract (or a sector wrapper around one) with the section 24 API."""

    __slots__ = ("contract", "engine", "inputs")

    def __init__(self, item, *, inputs: ResolutionInputs | None = None,
                 engine: ForwardResolutionEngine | None = None):
        # Imported here: the resolution engine itself imports generation modules.
        from ..resolution.engine import (
            ForwardResolutionEngine,
            ResolutionInputs,
            _unwrap,
        )

        self.contract = _unwrap(item)
        if inputs is not None and not isinstance(inputs, ResolutionInputs):
            raise ForwardValidationError("Expected resolution inputs")
        self.inputs = inputs
        self.engine = engine or ForwardResolutionEngine()

    def resolve(self, context, inputs: ResolutionInputs | None = None):
        """The full :class:`ForwardResolution` at the context's cutoff."""
        return self.engine.resolve_contract(self.contract, context, inputs or self.inputs)

    def required_observables(self, context, inputs=None):
        """Every benchmark fixing, FX fixing and measurement, with whether it is already satisfied."""
        return observable_needs(self.resolve(context, inputs))

    def required_inputs(self, context, inputs=None) -> tuple[Requirement, ...]:
        """Open non-observation inputs: elections, conditions, events, quantities, dates and parties."""
        resolution = self.resolve(context, inputs)
        needed = [r for r in resolution.unresolved_requirements if r.kind not in _DATA]
        if any(d.code == "parties_missing" for d in resolution.diagnostics):
            needed.append(Requirement(requirement_id="parties", component="obligations", kind=RequirementKind.INPUT,
                                      leg_id=resolution.leg_id,
                                      description="Buyer and seller are needed to generate obligations"))
        return tuple(needed)

    def generate_lifecycle(self, context, inputs=None):
        return self.resolve(context, inputs).lifecycle

    def generate_obligations(self, context, inputs=None):
        return self.resolve(context, inputs).obligations

    def generate_payoffs(self, context, inputs=None):
        resolution = self.resolve(context, inputs)
        return payoff_definitions(self.contract, quantity=resolution.quantities.payable)

    def generate_cashflows(self, context, inputs=None):
        """Determined payments as a shared cashflow collection."""
        return self.resolve(context, inputs).cashflows

    def generate_projections(self, context, inputs=None, *, allocation=None):
        """Expected payments, determined or still waiting for inputs; ``allocation`` splits across dates."""
        return payment_projections(self.resolve(context, inputs), allocation=allocation)

    def generate_exposures(self, context, inputs=None):
        return self.resolve(context, inputs).exposures


def forward(item, **options) -> Forward:
    return Forward(item, **options)


__all__ = ["Forward", "forward"]
