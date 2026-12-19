"""Resolution context, source selection and temporal policies."""

from dataclasses import replace

from ...core.calendar.types import UTCTimestamp
from .enums import MissingObservationPolicy, ObservationPerspective, RevisionPolicy
from .history.temporal import KnowledgeTimeSource, MissingTimestampPolicy
from .resolution import ResolutionPolicy
from .types import ObservationContext

__all__ = (
    "ObservationContext", "ResolutionPolicy", "KnowledgeTimeSource", "MissingTimestampPolicy",
    "MissingObservationPolicy", "ObservationPerspective", "RevisionPolicy", "as_of_context",
)


def as_of_context(knowledge_time, *, context=None, **changes):
    """Derive a context at an explicit cutoff, preserving unspecified provider and version pins."""
    instant = knowledge_time if isinstance(knowledge_time, UTCTimestamp) else UTCTimestamp(knowledge_time)
    return replace(context or ObservationContext(), as_of=instant.value, **changes)
