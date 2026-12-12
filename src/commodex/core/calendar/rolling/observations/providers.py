"""Immutable observation inventory with explicit revision and source precedence."""

import csv
from bisect import bisect_left, bisect_right
from datetime import datetime
from pathlib import Path
from types import MappingProxyType

from ...lifecycle.types import instant
from ..enums import AvailabilityPolicy, ObservationType
from ..exceptions import (
    ConflictingObservation,
    InvalidRollSpecification,
    RollInformationLeakError,
    UnavailableObservation,
)
from ..types import ObservationSettings, RollMarketObservation


def observation_available_at(record, settings):
    policy = settings.availability
    if policy == AvailabilityPolicy.PUBLISHED:
        value = record.published_at
    elif policy == AvailabilityPolicy.RECEIVED:
        value = record.received_at
    else:
        if record.published_at is None or record.received_at is None:
            return None
        value = max(record.published_at, record.received_at)
    return (
        None
        if value is None
        else max(value, record.recorded_at, record.observation_period_end)
    )


def is_observation_available(record, as_of, settings=None):
    settings = ObservationSettings() if settings is None else settings
    available = observation_available_at(record, settings)
    return (
        available is not None
        and available <= instant(as_of)
        and (settings.allow_preliminary or not record.is_preliminary)
    )


class InMemoryObservationProvider:
    def __init__(self, observations=(), *, settings=None, product_contracts=None):
        self.settings = ObservationSettings() if settings is None else settings
        values = tuple(observations)
        if any(not isinstance(o, RollMarketObservation) for o in values):
            raise TypeError("Expected RollMarketObservation records.")
        by_id = {}
        for record in values:
            if (
                record.observation_id in by_id
                and by_id[record.observation_id] != record
            ):
                raise ConflictingObservation("Conflicting duplicate observation ID.")
            by_id[record.observation_id] = record
        self._observations = tuple(
            sorted(
                by_id.values(),
                key=lambda o: (
                    o.observation_period_end,
                    o.contract_id,
                    o.observation_id,
                ),
            )
        )
        self._products = MappingProxyType(
            {key: tuple(value) for key, value in (product_contracts or {}).items()}
        )
        index = {}
        for record in self._observations:
            index.setdefault((record.contract_id, record.observation_type), []).append(
                record
            )
        self._index = MappingProxyType(
            {key: tuple(values) for key, values in index.items()}
        )
        self._period_ends = MappingProxyType(
            {
                key: tuple(o.observation_period_end for o in values)
                for key, values in self._index.items()
            }
        )

    def get_observations(self, contract_ids, observation_types, start, end, as_of):
        start, end, as_of = instant(start), instant(end), instant(as_of)
        if start > end:
            raise InvalidRollSpecification("Observation range is reversed.")
        kinds = {ObservationType.from_wire(v) for v in observation_types}
        contracts = set(contract_ids)
        candidates = []
        for contract_id in sorted(contracts):
            for kind in sorted(kinds, key=lambda k: k.value):
                key = contract_id, kind
                rows = self._index.get(key, ())
                ends = self._period_ends.get(key, ())
                left, right = bisect_left(ends, start), bisect_right(ends, end)
                candidates.extend(
                    o
                    for o in rows[left:right]
                    if is_observation_available(o, as_of, self.settings)
                )
        revisions = {}
        for record in candidates:
            key = (
                record.contract_id,
                record.observation_type,
                record.observation_timestamp,
                record.observation_period_end,
                record.source_id,
            )
            old = revisions.get(key)
            rank = lambda o: (observation_available_at(o, self.settings), o.recorded_at)
            if old is not None and rank(old) == rank(record) and old != record:
                raise ConflictingObservation(
                    "Ambiguous observation revisions at the same availability timestamp."
                )
            if old is None or rank(record) > rank(old):
                revisions[key] = record
        sources = {}
        for record in revisions.values():
            key = (
                record.contract_id,
                record.observation_type,
                record.observation_timestamp,
                record.observation_period_end,
            )
            sources.setdefault(key, []).append(record)
        result = []
        for records in sources.values():
            if len(records) > 1:
                priority = self.settings.source_priority
                ranked = [
                    o for source in priority for o in records if o.source_id == source
                ]
                if ranked:
                    record = ranked[0]
                elif len({o.value for o in records}) == 1:
                    record = min(records, key=lambda o: (o.source_id, o.observation_id))
                else:
                    raise ConflictingObservation(
                        "Conflicting providers require explicit source precedence."
                    )
            else:
                record = records[0]
            result.append(record)
        return tuple(
            sorted(
                result,
                key=lambda o: (
                    o.observation_period_end,
                    o.contract_id,
                    o.observation_type.value,
                    o.observation_id,
                ),
            )
        )

    def get_latest_observation(self, contract_id, observation_type, as_of):
        as_of = instant(as_of)
        records = self.get_observations(
            (contract_id,),
            (observation_type,),
            as_of - self.settings.max_age,
            as_of,
            as_of,
        )
        return records[-1] if records else None

    def get_available_contracts(self, product_id, as_of):
        allowed = set(self._products.get(product_id, ()))
        return tuple(
            sorted(
                {
                    o.contract_id
                    for o in self._observations
                    if o.contract_id in allowed
                    and is_observation_available(o, as_of, self.settings)
                }
            )
        )


class CSVObservationProvider(InMemoryObservationProvider):
    @classmethod
    def from_csv(cls, path, *, settings=None, max_bytes=10000000):
        path = Path(path)
        if path.stat().st_size > max_bytes:
            raise InvalidRollSpecification("Observation CSV exceeds its size bound.")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            result = []
            for row in reader:
                values = dict(row)
                for key in (
                    "observation_timestamp",
                    "observation_period_end",
                    "published_at",
                    "received_at",
                    "recorded_at",
                ):
                    raw = values.get(key)
                    values[key] = None if not raw else datetime.fromisoformat(raw)
                for key in ("is_preliminary", "is_corrected"):
                    raw = values.get(key, "false").lower()
                    if raw not in ("true", "false"):
                        raise InvalidRollSpecification(
                            "CSV Boolean fields must be true/false."
                        )
                    values[key] = raw == "true"
                if not values.get("revision_id"):
                    values["revision_id"] = None
                result.append(RollMarketObservation(**values))
        return cls(result, settings=settings)


class SyntheticObservationProvider(InMemoryObservationProvider):
    """Explicit caller-supplied synthetic observations, never inferred market records."""


class ObservationView:
    """An adapter pins the maximum information cutoff for trusted adaptive allocators."""

    def __init__(self, provider, as_of):
        self._provider, self.as_of = provider, instant(as_of)

    def _cutoff(self, as_of):
        value = self.as_of if as_of is None else instant(as_of)
        if value > self.as_of:
            raise RollInformationLeakError(
                "Adaptive allocator requested future information."
            )
        return value

    def get_observations(self, contract_ids, observation_types, start, end, as_of=None):
        cutoff = self._cutoff(as_of)
        return self._provider.get_observations(
            contract_ids, observation_types, start, min(instant(end), cutoff), cutoff
        )

    def get_latest_observation(self, contract_id, observation_type, as_of=None):
        return self._provider.get_latest_observation(
            contract_id, observation_type, self._cutoff(as_of)
        )

    def get_available_contracts(self, product_id, as_of=None):
        return self._provider.get_available_contracts(product_id, self._cutoff(as_of))


class ObservationAuditView(ObservationView):
    """Record the exact versions consumed by both selection and triggering."""

    def __init__(self, provider, as_of, settings):
        super().__init__(provider, as_of)
        self.settings = settings
        self.observation_ids = set()

    def get_observations(self, *args, **kwargs):
        records = tuple(
            o
            for o in super().get_observations(*args, **kwargs)
            if self.settings.allow_preliminary or not o.is_preliminary
        )
        for record in records:
            if not is_observation_available(record, self.as_of, self.settings):
                raise RollInformationLeakError(
                    "Provider returned an unavailable observation."
                )
            self.observation_ids.add(record.observation_id)
        return records

    def get_latest_observation(self, *args, **kwargs):
        record = super().get_latest_observation(*args, **kwargs)
        if (
            record is not None
            and record.is_preliminary
            and not self.settings.allow_preliminary
        ):
            return None
        if record is not None:
            if not is_observation_available(record, self.as_of, self.settings):
                raise RollInformationLeakError(
                    "Provider returned an unavailable observation."
                )
            self.observation_ids.add(record.observation_id)
        return record


def get_synchronised_observations(
    provider,
    outgoing,
    incoming,
    kind,
    *,
    as_of,
    lookback,
    count=1,
    settings=None,
    policy="raise",
):
    settings = (
        getattr(provider, "settings", ObservationSettings())
        if settings is None
        else settings
    )
    as_of = instant(as_of)
    records = provider.get_observations(
        (outgoing, incoming), (kind,), as_of - lookback, as_of, as_of
    )
    if any(not is_observation_available(o, as_of, settings) for o in records):
        raise RollInformationLeakError("Provider returned an unavailable observation.")
    pairs = {}
    for record in records:
        if record.contract_id not in (
            outgoing,
            incoming,
        ) or record.observation_type != ObservationType.from_wire(kind):
            raise ConflictingObservation(
                "Provider returned a different contract or observation type."
            )
        key = record.observation_timestamp, record.observation_period_end
        pair = pairs.setdefault(key, {})
        if record.contract_id in pair:
            raise ConflictingObservation(
                "Provider returned unresolved duplicate records."
            )
        pair[record.contract_id] = record
    from ..enums import ObservationPolicy

    policy = ObservationPolicy.from_wire(policy)
    if (
        policy == ObservationPolicy.REQUIRE_COMPLETE_WINDOW
        and not settings.expected_period_ends
    ):
        raise InvalidRollSpecification(
            "Complete-window observation policy requires explicitly expected eligible periods."
        )
    available = sorted(pairs)
    if policy == ObservationPolicy.USE_LAST_AVAILABLE:
        available = [
            key
            for key in available
            if outgoing in pairs[key] and incoming in pairs[key]
        ]
    periods = available[-count:]
    expected = [
        end for end in settings.expected_period_ends if as_of - lookback <= end <= as_of
    ][-count:]
    if (
        expected
        and policy != ObservationPolicy.USE_LAST_AVAILABLE
        and (len(expected) < count or [key[1] for key in periods] != expected)
    ):
        raise UnavailableObservation(
            "A required eligible observation period is missing."
        )
    if len(periods) < count:
        raise UnavailableObservation("Insufficient consecutive observation periods.")
    result = []
    for key in periods:
        pair = pairs[key]
        if outgoing not in pair or incoming not in pair:
            raise UnavailableObservation("Observation periods do not synchronise.")
        if as_of - key[1] > settings.max_age:
            raise UnavailableObservation("Observation is stale.")
        result.append((pair[outgoing], pair[incoming]))
    return tuple(result)
