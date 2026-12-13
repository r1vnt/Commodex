"""Effective-dated specification overrides reusing Core override semantics.

Changes such as contract-size or tick-size amendments produce new immutable
specifications for the applicable effective period without overwriting historical
contracts governed by prior versions.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from ...core.calendar.constants import UTC_TZ
from ...core.calendar.types import UTCTimestamp
from ...core.conventions.overrides import (
    OverrideConflictError,
    OverrideControlPolicy,
    OverrideOperation,
    OverridePolicyConfig,
    OverridePolicyViolationError,
)
from .base import ProductSpecification, _SECTIONS
from .identifiers import ContractId, SpecificationId, SpecificationVersion, _text
from .serialisation import fingerprint as compute_spec_fingerprint

__all__ = [
    "EffectiveSpecificationOverride",
    "OverrideControlPolicy",
    "OverrideOperation",
    "OverridePolicyConfig",
    "OverrideTargetCategory",
    "PROTECTED_SPECIFICATION_FIELDS",
    "SpecificationOverrideResult",
    "active_temporary_specification_overrides",
    "apply_specification_override",
    "apply_specification_overrides",
    "detect_specification_override_conflicts",
    "temporary_specification_override",
]

PROTECTED_SPECIFICATION_FIELDS: frozenset[str] = frozenset(
    {"specification_id", "product_id", "commodity_id", "version"}
)

_ACTIVE_TEMP_OVERRIDES: ContextVar[tuple[EffectiveSpecificationOverride, ...]] = ContextVar(
    "commodex_active_specification_overrides",
    default=(),
)


class OverrideTargetCategory(StrEnum):
    """Supported effective-dated specification amendment categories (Section 19.4)."""

    TICK_SIZE = "tick_size"
    CONTRACT_SIZE = "contract_size"
    LISTING_CYCLE = "listing_cycle"
    DELIVERY_POINT = "delivery_point"
    ELIGIBLE_GRADES = "eligible_grades"
    BENCHMARK_REFERENCE = "benchmark_reference"
    SETTLEMENT_RULE = "settlement_rule"
    QUANTITY_RESTRICTION = "quantity_restriction"
    TRADING_SESSION = "trading_session"
    PRODUCT_ALIAS = "product_alias"
    GENERAL = "general"


def _coerce_utc(value: datetime | UTCTimestamp | None, label: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if type(value) is datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{label} must be timezone-aware")
        return value.astimezone(UTC_TZ)
    raise TypeError(f"{label} must be a timezone-aware datetime or UTCTimestamp")


def _periods_overlap(
    start_a: date | None,
    end_a: date | None,
    start_b: date | None,
    end_b: date | None,
) -> bool:
    if end_a is not None and start_b is not None and end_a <= start_b:
        return False
    if end_b is not None and start_a is not None and end_b <= start_a:
        return False
    return True


@dataclass(frozen=True, slots=True)
class EffectiveSpecificationOverride:
    """Immutable, effective-dated specification override that never mutates historical records."""

    override_id: str
    target_specification_id: str
    field_path: tuple[str, ...]
    value: object
    operation: OverrideOperation | str = OverrideOperation.REPLACE
    category: OverrideTargetCategory | str = OverrideTargetCategory.GENERAL
    target_version: str | None = None
    contract_id: str | None = None
    priority: int = 0
    effective_from: date | None = None
    effective_to: date | None = None
    known_from: datetime | None = None
    reason: str | None = None
    source_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "override_id", _text(self.override_id, "override_id"))
        object.__setattr__(
            self,
            "target_specification_id",
            str(SpecificationId(self.target_specification_id)),
        )
        if isinstance(self.field_path, str):
            path = tuple(_text(p, "field_path[]") for p in self.field_path.split("."))
        else:
            path = tuple(_text(p, "field_path[]") for p in self.field_path)
        if not path:
            raise ValueError("field_path cannot be empty")
        object.__setattr__(self, "field_path", path)
        object.__setattr__(self, "operation", OverrideOperation(self.operation))
        object.__setattr__(self, "category", OverrideTargetCategory(self.category))
        if self.target_version is not None:
            object.__setattr__(self, "target_version", str(SpecificationVersion(self.target_version)))
        if self.contract_id is not None:
            object.__setattr__(self, "contract_id", str(ContractId(self.contract_id)))
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise TypeError("priority must be an integer")
        if self.effective_from is not None and type(self.effective_from) is not date:
            raise TypeError("effective_from must be an exact date")
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise TypeError("effective_to must be an exact date")
        if self.effective_from is not None and self.effective_to is not None and self.effective_from >= self.effective_to:
            raise ValueError("effective_from must precede effective_to")
        object.__setattr__(self, "known_from", _coerce_utc(self.known_from, "known_from"))
        if self.reason is not None:
            object.__setattr__(self, "reason", _text(self.reason, "reason"))
        if self.source_id is not None:
            object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))

    def applies_at(
        self,
        effective_date: date | None = None,
        as_of: datetime | UTCTimestamp | None = None,
        *,
        contract_id: str | None = None,
    ) -> bool:
        """Check whether this override applies on ``effective_date``, ``as_of``, and ``contract_id``."""
        if self.contract_id is not None and contract_id is not None and self.contract_id != str(contract_id):
            return False
        if self.contract_id is not None and contract_id is None:
            return False
        if effective_date is not None:
            if type(effective_date) is not date:
                raise TypeError("effective_date must be an exact date")
            if self.effective_from is not None and effective_date < self.effective_from:
                return False
            if self.effective_to is not None and effective_date >= self.effective_to:
                return False
        if as_of is not None:
            cutoff = _coerce_utc(as_of, "as_of")
            assert cutoff is not None
            if self.known_from is not None and self.known_from > cutoff:
                return False
        return True


@dataclass(frozen=True, slots=True)
class SpecificationOverrideResult:
    """Auditable non-mutating result of applying one or more specification overrides."""

    original_specification: ProductSpecification
    effective_specification: ProductSpecification
    applied_overrides: tuple[EffectiveSpecificationOverride, ...]
    changes: tuple[tuple[tuple[str, ...], object, object], ...]
    fingerprint: str


def detect_specification_override_conflicts(
    overrides: Iterable[EffectiveSpecificationOverride],
) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """Detect conflicting overrides targeting the same specification/path/priority with overlapping periods."""
    items = tuple(overrides)
    conflicts: list[tuple[str, str, tuple[str, ...]]] = []
    for i, a in enumerate(items):
        for b in items[i + 1 :]:
            if (
                a.target_specification_id == b.target_specification_id
                and a.field_path == b.field_path
                and a.priority == b.priority
                and a.contract_id == b.contract_id
                and _periods_overlap(a.effective_from, a.effective_to, b.effective_from, b.effective_to)
                and (a.value != b.value or a.operation != b.operation)
            ):
                conflicts.append((a.override_id, b.override_id, a.field_path))
    return tuple(conflicts)


def _apply_nested_mapping_op(
    container: dict[str, Any],
    subpath: tuple[str, ...],
    operation: OverrideOperation,
    value: object,
) -> tuple[object, object]:
    if len(subpath) == 1:
        key = subpath[0]
        before = container.get(key)
        if operation is OverrideOperation.REPLACE:
            container[key] = value
        elif operation is OverrideOperation.ADD:
            if key in container and isinstance(container[key], (tuple, list)):
                items = list(container[key])
                if isinstance(value, (tuple, list)):
                    items.extend(value)
                else:
                    items.append(value)
                container[key] = tuple(items)
            else:
                container[key] = value
        elif operation is OverrideOperation.MERGE:
            if not isinstance(value, Mapping):
                raise TypeError("MERGE operation requires a Mapping value")
            existing = container.get(key, {})
            if not isinstance(existing, Mapping):
                raise TypeError(f"Cannot merge into non-mapping field {key!r}")
            container[key] = {**existing, **value}
        elif operation is OverrideOperation.REMOVE:
            container.pop(key, None)
        elif operation in (OverrideOperation.RESET, OverrideOperation.DISABLE):
            container[key] = None
        return before, container.get(key)

    head = subpath[0]
    child = container.get(head)
    if child is None:
        child_dict: dict[str, Any] = {}
    elif isinstance(child, Mapping):
        child_dict = dict(child)
    else:
        raise TypeError(f"Cannot traverse non-mapping field {head!r}")
    before, after = _apply_nested_mapping_op(child_dict, subpath[1:], operation, value)
    container[head] = child_dict
    return before, after


def apply_specification_override(
    spec: ProductSpecification,
    override: EffectiveSpecificationOverride,
    *,
    effective_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    contract_id: str | None = None,
    policy: OverridePolicyConfig | None = None,
) -> SpecificationOverrideResult:
    """Apply a single effective-dated override non-destructively to ``spec``."""
    return apply_specification_overrides(
        spec,
        (override,),
        effective_date=effective_date,
        as_of=as_of,
        contract_id=contract_id,
        policy=policy,
    )


def apply_specification_overrides(
    spec: ProductSpecification,
    overrides: Iterable[EffectiveSpecificationOverride],
    *,
    effective_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    contract_id: str | None = None,
    policy: OverridePolicyConfig | None = None,
) -> SpecificationOverrideResult:
    """Apply effective-dated overrides in priority order without mutating ``spec``."""
    if not isinstance(spec, ProductSpecification):
        raise TypeError("spec must be a ProductSpecification")
    cfg = policy or OverridePolicyConfig()
    protected = PROTECTED_SPECIFICATION_FIELDS | cfg.protected_fields

    items = tuple(overrides)
    if any(not isinstance(o, EffectiveSpecificationOverride) for o in items):
        raise TypeError("overrides must contain EffectiveSpecificationOverride instances")

    applicable: list[EffectiveSpecificationOverride] = []
    for ovr in items:
        if ovr.target_specification_id != str(spec.specification_id):
            continue
        if ovr.target_version is not None and ovr.target_version != str(spec.version):
            continue
        if not ovr.applies_at(effective_date, as_of, contract_id=contract_id):
            continue
        if cfg.policy is OverrideControlPolicy.DENY:
            raise OverridePolicyViolationError(f"Override {ovr.override_id!r} denied by DENY policy")
        if ovr.field_path[0] in protected:
            raise OverridePolicyViolationError(
                f"Cannot override protected specification field {ovr.field_path[0]!r}"
            )
        if cfg.policy is OverrideControlPolicy.ALLOWLIST and ovr.field_path not in cfg.allowed_fields:
            raise OverridePolicyViolationError(
                f"Override field path {ovr.field_path!r} is not in allowlist"
            )
        if cfg.policy is OverrideControlPolicy.DENYLIST and ovr.field_path in cfg.denied_fields:
            raise OverridePolicyViolationError(
                f"Override field path {ovr.field_path!r} is blocked by denylist"
            )
        applicable.append(ovr)

    conflicts = detect_specification_override_conflicts(applicable)
    if conflicts:
        c = conflicts[0]
        raise ValueError(
            f"Conflicting specification overrides {c[0]!r} and {c[1]!r} on field_path {'.'.join(c[2])!r}"
        )

    ordered = sorted(applicable, key=lambda o: (o.priority, o.override_id))
    current = spec
    changes: list[tuple[tuple[str, ...], object, object]] = []

    for ovr in ordered:
        root = ovr.field_path[0]
        if root not in (*_SECTIONS, "parameters", "name", "venue_id", "status"):
            raise ValueError(f"Unsupported specification override target {root!r}")

        if len(ovr.field_path) == 1:
            before = getattr(current, root)
            if ovr.operation in (OverrideOperation.REMOVE, OverrideOperation.DISABLE, OverrideOperation.RESET):
                new_val: object = None
            elif ovr.operation is OverrideOperation.MERGE and isinstance(before, Mapping) and isinstance(ovr.value, Mapping):
                new_val = {**before, **ovr.value}
            else:
                new_val = ovr.value
            current = replace(current, **{root: new_val})
            changes.append((ovr.field_path, before, getattr(current, root)))
        else:
            existing_root = getattr(current, root)
            if existing_root is None:
                working: dict[str, Any] = {}
            elif isinstance(existing_root, Mapping):
                working = dict(existing_root)
            else:
                raise TypeError(
                    f"Nested path override on typed section {root!r} ({type(existing_root).__name__}) "
                    "requires replacing the section or targeting a Mapping section"
                )
            before, after = _apply_nested_mapping_op(working, ovr.field_path[1:], ovr.operation, ovr.value)
            current = replace(current, **{root: working})
            changes.append((ovr.field_path, before, after))

    return SpecificationOverrideResult(
        original_specification=spec,
        effective_specification=current,
        applied_overrides=tuple(ordered),
        changes=tuple(changes),
        fingerprint=compute_spec_fingerprint(current),
    )


def active_temporary_specification_overrides() -> tuple[EffectiveSpecificationOverride, ...]:
    """Return temporary specification overrides active in the current execution context."""
    return _ACTIVE_TEMP_OVERRIDES.get()


@contextmanager
def temporary_specification_override(
    *overrides: EffectiveSpecificationOverride,
) -> Iterator[tuple[EffectiveSpecificationOverride, ...]]:
    """Context-isolated temporary overrides safe across concurrent threads and async tasks."""
    if any(not isinstance(o, EffectiveSpecificationOverride) for o in overrides):
        raise TypeError("Expected EffectiveSpecificationOverride instances")
    prior = _ACTIVE_TEMP_OVERRIDES.get()
    combined = (*prior, *overrides)
    token = _ACTIVE_TEMP_OVERRIDES.set(combined)
    try:
        yield combined
    finally:
        _ACTIVE_TEMP_OVERRIDES.reset(token)
