"""Group commitments without merging payment dates or offsetting obligations."""

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .outright import ForwardContract
from .strip import strip


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPackage:
    package_id: str
    commitments: tuple[ForwardContract, ...]

    def __post_init__(self):
        object.__setattr__(self, "package_id", _text(self.package_id, "package_id"))
        items = tuple(self.commitments)
        if len(items) < 2 or not all(isinstance(c, ForwardContract) for c in items):
            raise ForwardValidationError("Supply at least two forward commitments")
        if len({c.instrument.instrument_id for c in items}) != len(items):
            raise ForwardValidationError("Duplicate package member")
        object.__setattr__(self, "commitments", items)

    def resolve(self, context, *, inputs=None):
        inputs = {} if inputs is None else inputs
        if set(inputs).difference(c.instrument.instrument_id for c in self.commitments):
            raise ForwardValidationError("Unknown forward package member")
        return tuple(c.resolve(context, **inputs.get(c.instrument.instrument_id, {})) for c in self.commitments)


def multi_period(package_id, commitments):
    package = ForwardPackage(package_id=package_id, commitments=commitments)
    periods = strip(package_id, (c.instrument for c in package.commitments))
    if len({((f.periods.delivery.start, f.periods.delivery.end) if f.periods.delivery else
             (f.delivery_terms.delivery_start, f.delivery_terms.delivery_end, f.maturity_date))
            for f in periods.forwards}) < 2:
        raise ForwardValidationError("Supply distinct contractual periods")
    return package
