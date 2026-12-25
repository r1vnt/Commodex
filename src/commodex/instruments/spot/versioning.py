"""Immutable contract history. Executions are independent SpotTrade records."""

from dataclasses import dataclass
from datetime import date, datetime

from ...core.calendar.types import UTCTimestamp
from ..base.metadata import known_from
from ..base.support.migrations import SchemaMigrations
from .contracts import SpotContract
from .exceptions import (
    InvalidSpotContractError,
    MissingSpotInputError,
    SpotSerialisationError,
)

SCHEMA_VERSION = "spot/2"

SCHEMA = SchemaMigrations(SCHEMA_VERSION, family="spot", error=SpotSerialisationError)


def _from_result_envelope(document):
    """The original result-only envelope carried a resolved spot result; nothing is re-evaluated."""
    _, data, diagnostics = document
    if not isinstance(data, tuple) or data[:2] != (
        "record", "commodex.instruments.spot.results.resolved_spot.ResolvedSpotInstrument",
    ):
        raise SpotSerialisationError("Expected a legacy spot result")
    return SCHEMA_VERSION, data, diagnostics


SCHEMA.register("spot.result/1", SCHEMA_VERSION, _from_result_envelope)


def migrate_document(document):
    """Upgrade an older envelope through the registered steps without re-evaluating any terms."""
    return SCHEMA.migrate(document)


def _instant(value):
    return value.value if isinstance(value, UTCTimestamp) else UTCTimestamp(value).value


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotContractHistory:
    """An append-only chain. Later recorded corrections may be retrospective."""

    original: SpotContract
    recorded_at: datetime
    amendments: tuple[SpotContract, ...] = ()

    def __post_init__(self):
        if not isinstance(self.original, SpotContract) or self.original.revisions:
            raise InvalidSpotContractError("Start history with the original contract")
        identity = self.original._contract_id()
        stamp = _instant(self.recorded_at)
        object.__setattr__(self, "recorded_at", stamp)
        object.__setattr__(self, "amendments", tuple(self.amendments))
        previous = self.original
        versions = {previous.version}
        for current in self.amendments:
            if not isinstance(current, SpotContract) or not current.revisions:
                raise InvalidSpotContractError("Expected a contract amendment")
            revision = current.revisions[-1]
            if (current.instrument.contract_id != identity or revision.contract_id != identity
                    or current.instrument.instrument_id != previous.instrument.instrument_id
                    or current.instrument.trade_date != previous.instrument.trade_date
                    or current.revisions[:-1] != previous.revisions or revision.from_version != previous.version
                    or revision.to_version != current.version or current.version in versions
                    or revision.recorded_at is None or revision.recorded_at.value < stamp):
                raise InvalidSpotContractError("Inconsistent spot revision chain")
            versions.add(current.version)
            previous, stamp = current, revision.recorded_at.value

    def amend(self, *, new_version, effective_date, recorded_at, reason, **changes):
        prior = self.amendments[-1] if self.amendments else self.original
        updated = prior.amend(new_version=new_version, effective_date=effective_date, reason=reason,
                              recorded_at=recorded_at, **changes)
        return SpotContractHistory(original=self.original, recorded_at=self.recorded_at,
                                   amendments=(*self.amendments, updated))

    def resolve(self, effective_date: date, *, as_of: datetime | UTCTimestamp) -> SpotContract:
        if type(effective_date) is not date:
            raise TypeError("An effective date is required")
        cutoff = _instant(as_of)
        start = self.original.instrument.dates.contract_effective_date or self.original.instrument.trade_date
        if start > effective_date or self.recorded_at > cutoff:
            raise MissingSpotInputError("No contract available at the requested dates")
        chosen = self.original
        for contract in self.amendments:
            revision = contract.revisions[-1]
            if revision.recorded_at.value > cutoff:
                break
            if revision.effective_date <= effective_date:
                chosen = contract
        metadata = chosen.instrument.metadata
        known = known_from(metadata) if metadata else None
        if known and known.value > cutoff:
            raise MissingSpotInputError("Contract provenance exceeds the knowledge cutoff")
        return chosen
