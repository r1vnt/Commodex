"""Generate individual views or resolve once and reuse the immutable result."""

from .cashflows import generate_cashflows, generate_payment_schedule
from .lifecycle import generate_lifecycle
from .obligations import generate_obligations
from .observables import required_observables
from .payoffs import generate_payoffs


class SpotGenerationMixin:
    """Shared interface for a definition and its party-bound contract."""

    __slots__ = ()

    def resolve(self, context, **inputs):
        from ..resolution.engine import resolve_spot

        return resolve_spot(self, context, **inputs)

    def required_observables(self, context=None):
        return required_observables(self, context)

    def _generation_result(self, context, *, strict=True, **inputs):
        return self.resolve(context, strict=strict, **inputs)

    def generate_lifecycle(self, context, **inputs):
        return generate_lifecycle(self._generation_result(context, **inputs))

    def generate_obligations(self, context, **inputs):
        return generate_obligations(self._generation_result(context, **inputs))

    def generate_payoffs(self, context, **inputs):
        return generate_payoffs(self._generation_result(context, **inputs))

    def generate_cashflows(self, context, **inputs):
        return generate_cashflows(self._generation_result(context, **inputs))

    def generate_payment_schedule(self, context, *, convention_kind=None, **inputs):
        return generate_payment_schedule(self._generation_result(context, **inputs),
                                         convention_kind=convention_kind)


__all__ = [
    "required_observables", "generate_lifecycle", "generate_payoffs",
    "generate_cashflows", "generate_obligations", "generate_payment_schedule",
]
