"""Provider attribution records and derived-work attribution propagation (Section 40)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...specifications.identifiers import _text
from .types import _opt_text

__all__ = (
    "AttributionRecord",
    "merge_attributions",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AttributionRecord:
    """Declarative source attribution notice retained across derived observations."""

    provider_id: str
    attribution_text: str
    copyright_notice: str | None = None
    source_references: tuple[str, ...] = ()
    required_for_derived_works: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "provider_id", _text(self.provider_id, "provider_id"))
        object.__setattr__(self, "attribution_text", _text(self.attribution_text, "attribution_text"))
        object.__setattr__(self, "copyright_notice", _opt_text(self.copyright_notice, "copyright_notice"))
        object.__setattr__(
            self,
            "source_references",
            tuple(sorted({_text(r, "source_reference") for r in self.source_references})),
        )
        if not isinstance(self.required_for_derived_works, bool):
            raise TypeError("required_for_derived_works must be a bool")


def merge_attributions(records: Sequence[AttributionRecord]) -> tuple[AttributionRecord, ...]:
    """Deduplicate and preserve all upstream provider attributions in deterministic order."""
    seen: dict[tuple[str, str, str | None], set[str]] = {}
    req_flags: dict[tuple[str, str, str | None], bool] = {}

    for rec in records:
        if not isinstance(rec, AttributionRecord):
            raise TypeError("All records must be AttributionRecord instances")
        key = (rec.provider_id, rec.attribution_text, rec.copyright_notice)
        seen.setdefault(key, set()).update(rec.source_references)
        req_flags[key] = req_flags.get(key, False) or rec.required_for_derived_works

    return tuple(
        AttributionRecord(
            provider_id=k[0],
            attribution_text=k[1],
            copyright_notice=k[2],
            source_references=tuple(sorted(seen[k])),
            required_for_derived_works=req_flags[k],
        )
        for k in sorted(seen.keys(), key=lambda x: (x[0], x[1], x[2] or ""))
    )
