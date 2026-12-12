"""Versioned provider-specific methodology data; no assumed official index rules."""

from dataclasses import dataclass, replace
from datetime import date
from threading import RLock

from ...lifecycle.types import instant
from ...types import CalendarProvenance
from ..exceptions import (
    InvalidRollSpecification,
    RollInformationLeakError,
)
from ..roll_windows import RollWindow, validate_roll_window
from ..types import freeze_provenance, identifier


@dataclass(frozen=True, slots=True)
class IndexRollMethodology:
    methodology_id: str
    provider_id: str
    version: str
    effective_from: date
    effective_to: date | None
    published_at: object
    recorded_at: object
    calendar_id: str
    calendar_version: str
    timezone: str
    designated_contract_ids: tuple[str, ...]
    transfer_windows: tuple[RollWindow, ...]
    provenance: tuple[CalendarProvenance, ...] = ()
    verification_status: str = "unverified"

    def __post_init__(self):
        from zoneinfo import ZoneInfo

        for name in (
            "methodology_id",
            "provider_id",
            "version",
            "calendar_id",
            "calendar_version",
            "timezone",
        ):
            identifier(getattr(self, name))
        ZoneInfo(self.timezone)
        if (
            type(self.effective_from) is not date
            or self.effective_to is not None
            and (
                type(self.effective_to) is not date
                or self.effective_to <= self.effective_from
            )
        ):
            raise InvalidRollSpecification("Invalid methodology effective period.")
        for name in ("published_at", "recorded_at"):
            object.__setattr__(self, name, instant(getattr(self, name)))
        ids = tuple(identifier(value) for value in self.designated_contract_ids)
        if not ids or len(set(ids)) != len(ids):
            raise InvalidRollSpecification(
                "Designated contract inventory must be nonempty and unique."
            )
        object.__setattr__(self, "designated_contract_ids", ids)
        windows = tuple(self.transfer_windows)
        if not windows or any(
            not isinstance(w, RollWindow)
            or type(w.trade_date) is not date
            or not w.intervals.intervals
            for w in windows
        ):
            raise InvalidRollSpecification(
                "Methodology must supply explicit labelled transfer windows."
            )
        validate_roll_window(
            windows,
            as_of=min(
                w.intervals.intervals[0].start for w in windows if w.intervals.intervals
            ),
        )
        object.__setattr__(self, "transfer_windows", windows)
        object.__setattr__(self, "provenance", freeze_provenance(self.provenance))
        if self.verification_status not in (
            "unverified",
            "synthetic",
            "independently_verified",
            "official_reference_verified",
        ):
            raise InvalidRollSpecification("Unknown index verification status.")


def validate_index_methodology(methodology, *, as_of, on_date, require_verified=True):
    as_of = instant(as_of)
    if max(methodology.published_at, methodology.recorded_at) > as_of:
        raise RollInformationLeakError(
            "Index amendment was unavailable at the decision."
        )
    if (
        type(on_date) is not date
        or on_date < methodology.effective_from
        or methodology.effective_to is not None
        and on_date >= methodology.effective_to
    ):
        raise InvalidRollSpecification(
            "Index methodology is not effective on the selected date."
        )
    if require_verified:
        from ...lifecycle.event_graphs import _verified_sources

        if methodology.verification_status not in (
            "independently_verified",
            "official_reference_verified",
        ) or not _verified_sources(methodology.provenance, as_of):
            raise InvalidRollSpecification(
                "Index methodology lacks independently reviewed source coverage."
            )
    return True


class IndexMethodologyRegistry:
    def __init__(self, records=()):
        self._records = ()
        self._lock = RLock()
        self._frozen = False
        self.register_many(records)

    def register_many(self, records):
        records = tuple(records)
        if any(not isinstance(r, IndexRollMethodology) for r in records):
            raise TypeError("Expected IndexRollMethodology records.")
        with self._lock:
            if self._frozen:
                raise InvalidRollSpecification("Index methodology registry is frozen.")
            combined = self._records + records
            if len({(r.methodology_id, r.version) for r in combined}) != len(combined):
                raise InvalidRollSpecification("Duplicate index methodology version.")
            self._records = combined

    def snapshot(self):
        with self._lock:
            return self._records

    def freeze(self):
        with self._lock:
            self._frozen = True

    def is_frozen(self):
        with self._lock:
            return self._frozen

    def clone(self):
        return IndexMethodologyRegistry(self.snapshot())

    def get(
        self, methodology_id, *, as_of, on_date, version=None, require_verified=True
    ):
        as_of = instant(as_of)
        if type(on_date) is not date:
            raise TypeError("Methodology effective-date lookup requires a date.")
        records = [
            r
            for r in self.snapshot()
            if r.methodology_id == methodology_id
            and (version is None or version == r.version)
            and r.effective_from <= on_date
            and (r.effective_to is None or on_date < r.effective_to)
            and max(r.published_at, r.recorded_at) <= as_of
        ]
        if not records:
            raise InvalidRollSpecification(
                "No historically available index methodology."
            )
        records.sort(key=lambda r: (r.published_at, r.recorded_at))
        if len(records) > 1 and (records[-1].published_at, records[-1].recorded_at) == (
            records[-2].published_at,
            records[-2].recorded_at,
        ):
            raise InvalidRollSpecification("Conflicting index methodology amendments.")
        selected = records[-1]
        validate_index_methodology(
            selected, as_of=as_of, on_date=on_date, require_verified=require_verified
        )
        return selected


def build_index_roll_strategy(
    methodology, base_strategy, *, as_of, on_date, require_verified=True
):
    validate_index_methodology(
        methodology, as_of=as_of, on_date=on_date, require_verified=require_verified
    )
    if base_strategy.weight_profile.transfer_steps != len(methodology.transfer_windows):
        raise InvalidRollSpecification(
            "Index weights and source transfer inventory have different step counts."
        )
    from ..types import ContractSelectionSpec

    # Source windows retain their trade-date labels across overnight and mixed-zone sessions.
    window = replace(
        base_strategy.window,
        window_type="index",
        explicit_intervals=(),
        explicit_windows=methodology.transfer_windows,
    )
    selector = ContractSelectionSpec(
        "benchmark_designated",
        target_count=len(methodology.designated_contract_ids),
        designated_contract_ids=methodology.designated_contract_ids,
    )
    end = min(
        (
            d
            for d in (methodology.effective_to, base_strategy.effective_to)
            if d is not None
        ),
        default=None,
    )
    return replace(
        base_strategy,
        selector=selector,
        window=window,
        effective_from=max(methodology.effective_from, base_strategy.effective_from),
        effective_to=end,
        version=f"{base_strategy.version}/index:{methodology.methodology_id}@{methodology.version}",
        published_at=max(methodology.published_at, base_strategy.published_at)
        if base_strategy.published_at
        else methodology.published_at,
        recorded_at=max(methodology.recorded_at, base_strategy.recorded_at)
        if base_strategy.recorded_at
        else methodology.recorded_at,
        provenance=base_strategy.provenance + methodology.provenance,
        methodology=methodology,
    )
