"""Schema migrations for serialised instrument documents, shared by every family.

A family keeps one :class:`SchemaMigrations` for its document envelope
``(schema, data, extra)``. Older documents are upgraded step by step: each
registered step names the version it reads and the version it writes, the
chain must end at the current version and no loop may form. Migrations
rewrite documents only; they never re-evaluate contractual terms.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from threading import RLock

from ..exceptions import InstrumentSerialisationError

__all__ = ["SchemaMigrations", "rename_record_fields"]

_MAX_STEPS = 64


class SchemaMigrations:
    """The upgrade steps of one family's document schema."""

    def __init__(self, current: str, *, family: str, error: type[Exception] = InstrumentSerialisationError):
        if not isinstance(current, str) or not current.strip():
            raise InstrumentSerialisationError("A schema needs a current version")
        self.current, self.family, self.error = current, family, error
        self._steps: dict[str, tuple[str, Callable]] = {}
        self._lock = RLock()

    def register(self, from_version: str, to_version: str, upgrade: Callable[[object], object]) -> None:
        """Register one upgrade step. Each source version may have one step, and no loop may form."""
        if not callable(upgrade):
            raise self.error("A migration must be callable")
        with self._lock:
            if from_version in self._steps:
                raise self.error(f"A migration from {from_version} is already registered")
            seen, step = {from_version}, to_version
            while step in self._steps:
                step = self._steps[step][0]
                if step in seen:
                    raise self.error("Migrations would form a loop")
                seen.add(step)
            self._steps[from_version] = (to_version, upgrade)

    def steps(self) -> Mapping[str, str]:
        with self._lock:
            return {source: target for source, (target, _) in sorted(self._steps.items())}

    def migrate(self, document):
        """Upgrade an envelope to :attr:`current`, one registered step at a time."""
        if not isinstance(document, tuple) or len(document) != 3:
            raise self.error(f"Invalid {self.family} document envelope")
        version, count = document[0], 0
        while version != self.current:
            with self._lock:
                step = self._steps.get(version)
            if step is None:
                raise self.error(f"Unsupported {self.family} schema {version!r}")
            target, upgrade = step
            document = upgrade(document)
            if not isinstance(document, tuple) or len(document) != 3 or document[0] != target:
                raise self.error(f"Migration from {version} did not produce a {target} document")
            version, count = target, count + 1
            if count > _MAX_STEPS:
                raise self.error("Migration chain too long")
        return document


def rename_record_fields(tag: str, renames: Mapping[str, str]) -> Callable[[object], object]:
    """A helper for writing migrations: rename fields of every packed ``("record", tag, fields)`` value."""
    def walk(value):
        if isinstance(value, tuple):
            if len(value) == 3 and value[0] == "record" and value[1] == tag and isinstance(value[2], Mapping):
                return ("record", tag, {renames.get(k, k): walk(v) for k, v in value[2].items()})
            return tuple(walk(v) for v in value)
        if isinstance(value, Mapping):
            return {k: walk(v) for k, v in value.items()}
        return value
    return walk
