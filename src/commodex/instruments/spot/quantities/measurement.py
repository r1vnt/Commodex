"""Point-in-time reconciliation for alternative measurements of the same parcel."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ...cashflows.money import _exact_decimal
from ...observables.enums import ObservationOrigin, ObservationStatus
from ...observables.quantities.types import MeasurementMethod, QuantityObservation
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError
from .measured import known_at, record_id


class DisputePolicy(StrEnum):
    DISPUTE = "dispute"
    PREFER = "prefer"
    ERROR = "error"


@dataclass(frozen=True, slots=True, kw_only=True)
class MeasurementPolicy:
    """Sources precede methods. An absolute tolerance is expressed in the reconciliation unit."""

    sources: tuple[str, ...] = ()
    methods: tuple[MeasurementMethod, ...] = ()
    tolerance: Decimal = Decimal(0)
    on_conflict: DisputePolicy = DisputePolicy.DISPUTE
    allow_estimates: bool = False

    def __post_init__(self):
        if isinstance(self.sources, str) or isinstance(self.methods, str):
            raise SpotValidationError("Supply ordered source and method collections")
        sources = tuple(_text(item, "source") for item in self.sources)
        methods = tuple(MeasurementMethod(item) for item in self.methods)
        if len(set(sources)) != len(sources) or len(set(methods)) != len(methods):
            raise SpotValidationError("Duplicate measurement precedence")
        tolerance = _exact_decimal(self.tolerance, "tolerance")
        if tolerance < 0 or type(self.allow_estimates) is not bool:
            raise SpotValidationError("Invalid measurement policy")
        object.__setattr__(self, "sources", sources)
        object.__setattr__(self, "methods", methods)
        object.__setattr__(self, "tolerance", tolerance)
        object.__setattr__(self, "on_conflict", DisputePolicy(self.on_conflict))

    def rank(self, item):
        def priority(values, key):
            return values.index(key) if key in values else len(values)
        return priority(self.sources, item.source_reference), priority(self.methods, item.measurement_method)


@dataclass(frozen=True, slots=True)
class MeasurementResolution:
    selected: QuantityObservation | None
    candidates: tuple[QuantityObservation, ...]
    unit: str
    spread: Decimal | None
    disputed: bool
    reason: str | None = None


def reconcile_measurements(records, *, unit, as_of, policy=MeasurementPolicy()) -> MeasurementResolution:
    """Preserve original records. Corrections supersede only their own visible ancestors."""
    cutoff = UTCTimestamp(as_of).value
    visible = {}
    for item in records:
        if not isinstance(item, QuantityObservation) or not item.source_reference or not item.value.is_finite():
            raise SpotValidationError("Expected a finite observation with an identified source")
        if known_at(item) > cutoff:
            continue
        key = record_id(item)
        if key in visible and visible[key] != item:
            raise SpotValidationError(f"Conflicting quantity record {key}")
        visible[key] = item
    def scope(item):
        return (item.quantity_stage, item.commodity, item.location, item.measurement_basis,
                item.reference_conditions, item.measurement_interval, item.reference_date)

    superseded = set()
    for item in visible.values():
        parent = item.metadata.get("supersedes")
        if parent is not None:
            prior = visible.get(parent)
            if prior is not None and (known_at(prior) > known_at(item) or
                                      prior.source_reference != item.source_reference or
                                      scope(prior) != scope(item)):
                raise SpotValidationError("Incompatible measurement correction")
            superseded.add(parent)
    eligible = tuple(sorted((
        item for key, item in visible.items() if key not in superseded
        and item.status in (ObservationStatus.FINAL, ObservationStatus.CORRECTED)
        and item.origin not in (ObservationOrigin.FORECAST, ObservationOrigin.SIMULATED)
        and (item.origin != ObservationOrigin.ESTIMATED or policy.allow_estimates)
    ), key=lambda item: (policy.rank(item), record_id(item))))
    if not eligible:
        return MeasurementResolution(None, (), unit, None, False, "No eligible measurement")
    if any(scope(item) != scope(eligible[0]) for item in eligible):
        raise SpotValidationError("Reconcile only like stages, parcels, periods and measurement conditions")
    values = tuple(item.convert_unit(unit).value for item in eligible)
    spread = max(values) - min(values)
    conflict = spread > policy.tolerance
    if conflict and policy.on_conflict == DisputePolicy.ERROR:
        raise SpotValidationError("Quantity measurements disagree")
    if conflict:
        best = policy.rank(eligible[0])
        tied = tuple(value for item, value in zip(eligible, values) if policy.rank(item) == best)
        if policy.on_conflict != DisputePolicy.PREFER or max(tied) - min(tied) > policy.tolerance:
            return MeasurementResolution(None, eligible, unit, spread, True, "Disputed measurement")
    return MeasurementResolution(eligible[0], eligible, unit, spread, conflict,
                                 "Resolved by explicit precedence" if conflict else None)
