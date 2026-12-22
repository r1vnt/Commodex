"""Layered convention composition: inherit parameters across resolution scopes.

Resolution selects one winning definition per family, and overrides apply
explicit, reasoned patches to a single definition. Composition fills the gap
between them, implementing the ``INHERITED`` resolution policy. It stacks
definitions of one family from the broadest scope (global) to the narrowest
(contract). A narrower layer replaces only the parameters it states and
inherits everything else.

Guarantees:

* Inputs are never mutated. The result is a new immutable :class:`ConventionSpec`.
* Every effective parameter records the layer that supplied it.
* A layer flagged ``mandatory`` (or given explicit ``locked`` keys) cannot be
  contradicted by a narrower layer. Restating the same value is allowed.
* Layer order comes from the resolution hierarchy, never from argument order,
  so composition is deterministic and fingerprinted.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, ClassVar, Final

from .enums import ConventionFamily
from .exceptions import ConflictingConventionError, ConventionError, ConventionNotFoundError
from .registry import ConventionRegistry, ConventionRegistrySnapshot
from .resolution import (
    DEFAULT_RESOLUTION_HIERARCHY,
    ResolutionConfig,
    ResolutionContext,
    ResolutionLevel,
    _infer_level,
    filter_candidates,
    find_candidates,
    rank_candidates,
)
from .serialisation import fingerprint as compute_fingerprint
from .types import (
    ConventionContext,
    ConventionMetadata,
    ConventionReference,
    ConventionSource,
    ConventionSpec,
    EffectivePeriod,
)

__all__ = [
    "ComposedConvention",
    "CompositionConflict",
    "CompositionConflictError",
    "CompositionLayer",
    "ConventionCompositionError",
    "MergeStrategy",
    "ParameterPath",
    "ParameterProvenance",
    "compose_family",
    "compose_layers",
    "explain_composition",
]

ParameterPath = tuple[str, ...]

_MISSING: Final[object] = object()


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ConventionCompositionError(ConventionError, ValueError):
    """Raised when layers cannot form a valid composition (shape, family, period)."""

    default_code: ClassVar[str] = "CONV_CMP_001"


class CompositionConflictError(ConventionCompositionError, ConflictingConventionError):
    """Raised in strict mode when a narrower layer contradicts a locked broader layer."""

    default_code: ClassVar[str] = "CONV_CMP_002"


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class MergeStrategy(StrEnum):
    """How a narrower layer's parameter replaces an inherited one."""

    DEEP = "deep"
    """Nested mappings merge key by key. Provenance is tracked per leaf path."""

    REPLACE = "replace"
    """A narrower top-level key replaces the inherited value wholesale."""


@dataclass(frozen=True, slots=True)
class CompositionLayer:
    """One definition placed at a resolution level within a composition stack.

    ``level`` defaults to the level resolution infers from the spec's ``scope``
    or scope-matching parameters. ``locked`` lists parameter paths that
    narrower layers may not change. A spec whose ``mandatory`` parameter is
    ``True`` locks every path it supplies.
    """

    spec: ConventionSpec
    level: ResolutionLevel | None = None
    locked: frozenset[ParameterPath] = frozenset()
    provider_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.spec, ConventionSpec):
            raise TypeError("CompositionLayer.spec must be a ConventionSpec")
        level = _infer_level(self.spec) if self.level is None else ResolutionLevel(self.level)
        object.__setattr__(self, "level", level)
        if isinstance(self.locked, str):
            raise TypeError("locked must be a collection of paths, e.g. {'currency', 'lag.days'}")
        object.__setattr__(self, "locked", frozenset(_path(p) for p in self.locked))

    @property
    def mandatory(self) -> bool:
        return self.spec.parameters.get("mandatory") is True

    @property
    def reference(self) -> ConventionReference:
        return self.spec.reference

    def is_locked(self, path: ParameterPath) -> bool:
        """Return True if this layer locks ``path`` or any ancestor of it."""
        if self.mandatory:
            return True
        return any(path[: len(lock)] == lock for lock in self.locked)


@dataclass(frozen=True, slots=True)
class ParameterProvenance:
    """The layer that supplied an effective parameter value."""

    path: ParameterPath
    level: ResolutionLevel
    convention_id: str
    version: str
    overridden: tuple[ResolutionLevel, ...] = ()
    """Broader levels whose different value at this path was replaced."""

    @property
    def key(self) -> str:
        return ".".join(self.path)


@dataclass(frozen=True, slots=True)
class CompositionConflict:
    """A narrower layer contradicting a broader one at a parameter path."""

    path: ParameterPath
    category: str
    """``locked`` (broader layer forbids change) or ``shape`` (mapping vs scalar)."""
    broader: ConventionReference
    broader_level: ResolutionLevel
    narrower: ConventionReference
    narrower_level: ResolutionLevel
    broader_value: object
    narrower_value: object

    @property
    def message(self) -> str:
        key = ".".join(self.path)
        if self.category == "locked":
            return (
                f"{self.narrower_level.value} layer {self.narrower.convention_id!r} changes "
                f"locked parameter {key!r} from {self.broader_value!r} to {self.narrower_value!r} "
                f"set by {self.broader_level.value} layer {self.broader.convention_id!r}"
            )
        return (
            f"{self.narrower_level.value} layer {self.narrower.convention_id!r} changes the shape "
            f"of {key!r} inherited from {self.broader_level.value} layer "
            f"{self.broader.convention_id!r} (mapping vs scalar)"
        )


@dataclass(frozen=True, slots=True)
class ComposedConvention:
    """Auditable composition outcome: effective spec plus per-parameter provenance."""

    spec: ConventionSpec
    layers: tuple[CompositionLayer, ...]
    """Applied layers, broadest first."""
    strategy: MergeStrategy
    provenance: Mapping[ParameterPath, ParameterProvenance]
    conflicts: tuple[CompositionConflict, ...] = ()
    warnings: tuple[str, ...] = ()
    fingerprint: str = ""

    @property
    def parameters(self) -> Mapping[str, object]:
        return self.spec.parameters

    @property
    def family(self) -> ConventionFamily:
        return ConventionFamily(self.spec.family)

    @property
    def levels(self) -> tuple[ResolutionLevel, ...]:
        return tuple(layer.level for layer in self.layers)  # type: ignore[misc]

    def source_of(self, path: str | Sequence[str]) -> ParameterProvenance:
        """Return provenance for a parameter, e.g. ``"currency"`` or ``"lag.days"``.

        A mapping-valued key under ``DEEP`` resolves to its narrowest contributor.
        """
        target = _path(path)
        if target in self.provenance:
            return self.provenance[target]
        children = [p for k, p in self.provenance.items() if k[: len(target)] == target]
        if not children:
            raise KeyError(f"No composed parameter {'.'.join(target)!r}")
        return max(children, key=lambda p: _rank(p.level))

    def contributed_by(self, level: ResolutionLevel | str) -> tuple[ParameterPath, ...]:
        """Paths whose effective value comes from ``level``."""
        lvl = ResolutionLevel(level)
        return tuple(sorted(k for k, p in self.provenance.items() if p.level is lvl))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _path(value: str | Sequence[str]) -> ParameterPath:
    parts = tuple(value.split(".")) if isinstance(value, str) else tuple(value)
    if not parts or any(not isinstance(p, str) or not p.strip() for p in parts):
        raise ValueError(f"Invalid parameter path {value!r}")
    return tuple(p.strip() for p in parts)


_BREADTH: Final[dict[ResolutionLevel, int]] = {
    lvl: idx for idx, lvl in enumerate(reversed(DEFAULT_RESOLUTION_HIERARCHY))
}


def _rank(level: ResolutionLevel) -> int:
    """0 for GLOBAL (broadest), rising toward EXPLICIT_OVERRIDE (narrowest)."""
    return _BREADTH[level]


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    return value


def _leaves(value: Mapping[str, Any], prefix: ParameterPath = ()) -> Iterable[tuple[ParameterPath, Any]]:
    for key, item in value.items():
        path = (*prefix, key)
        if isinstance(item, Mapping) and item:
            yield from _leaves(item, path)
        else:
            yield path, item


def _get(container: Mapping[str, Any], path: ParameterPath) -> object:
    node: Any = container
    for seg in path:
        if not isinstance(node, Mapping) or seg not in node:
            return _MISSING
        node = node[seg]
    return node


def _intersect(periods: Iterable[EffectivePeriod]) -> EffectivePeriod | None:
    periods = tuple(periods)
    starts = [p.start for p in periods if p.start is not None]
    ends = [p.end for p in periods if p.end is not None]
    start = max(starts) if starts else None
    end = min(ends) if ends else None
    if start is not None and end is not None and start >= end:
        return None
    return EffectivePeriod(start, end)


def _merge_metadata(layers: Sequence[CompositionLayer]) -> ConventionMetadata:
    sources: dict[ConventionSource, None] = {}
    for layer in layers:
        sources.update(dict.fromkeys(layer.spec.metadata.sources))
    description = next(
        (lay.spec.metadata.description for lay in reversed(layers) if lay.spec.metadata.description),
        "",
    )
    return ConventionMetadata(description=description, sources=tuple(sources))


def _coerce_layers(
    layers: Iterable[CompositionLayer | ConventionSpec],
) -> tuple[CompositionLayer, ...]:
    out = tuple(
        item if isinstance(item, CompositionLayer) else CompositionLayer(item) for item in layers
    )
    if not out:
        raise ConventionCompositionError("Composition requires at least one layer")
    return out


# ---------------------------------------------------------------------------
# Composition engine
# ---------------------------------------------------------------------------


def compose_layers(
    layers: Iterable[CompositionLayer | ConventionSpec],
    *,
    strategy: MergeStrategy | str = MergeStrategy.DEEP,
    convention_id: str | None = None,
    version: str | None = None,
    context: ConventionContext | None = None,
    strict: bool = True,
) -> ComposedConvention:
    """Compose same-family definitions into one effective spec, broadest layer first.

    Layers are ordered by resolution level regardless of argument order. Two
    layers at the same level are ambiguous and rejected. The result takes its
    identity from the narrowest layer unless ``convention_id`` or ``version``
    is given. Its effective period is the intersection of the layers' periods,
    its required context is their union, and its publication time is the latest.

    When ``context`` is given, every layer must be effective for it. With
    ``strict`` (the default) any conflict raises
    :class:`CompositionConflictError`. Otherwise the narrower value wins and
    the conflict is recorded on the result.
    """
    merge = MergeStrategy(strategy)
    stack = _coerce_layers(layers)

    families = {ConventionFamily(layer.spec.family) for layer in stack}
    if len(families) != 1:
        raise ConventionCompositionError(
            "Composition layers must share one family",
            candidates=sorted(f.value for f in families),
        )
    family = families.pop()

    stack = tuple(sorted(stack, key=lambda lay: _rank(lay.level)))  # type: ignore[arg-type]
    seen: dict[ResolutionLevel, CompositionLayer] = {}
    for layer in stack:
        assert layer.level is not None
        if layer.level in seen:
            raise ConventionCompositionError(
                f"Two layers at level {layer.level.value!r}; composition needs one per level",
                family=family,
                candidates=(str(seen[layer.level].spec.convention_id), str(layer.spec.convention_id)),
            )
        seen[layer.level] = layer

    if context is not None:
        for layer in stack:
            try:
                layer.spec.validate_effectivity(context)
            except ValueError as exc:
                raise ConventionCompositionError(
                    f"Layer {layer.spec.convention_id!r} is not effective for the context: {exc}",
                    convention_id=layer.spec.convention_id,
                    family=family,
                    cause=exc,
                ) from exc

    period = _intersect(layer.spec.effective_period for layer in stack)
    if period is None:
        raise ConventionCompositionError(
            "Layer effective periods do not overlap",
            family=family,
            candidates=[str(layer.spec.convention_id) for layer in stack],
        )

    merged: dict[str, Any] = {}
    owner: dict[ParameterPath, CompositionLayer] = {}
    overridden: dict[ParameterPath, list[ResolutionLevel]] = {}
    conflicts: list[CompositionConflict] = []

    def conflict(path: ParameterPath, category: str, broad: CompositionLayer,
                 narrow: CompositionLayer, old: object, new: object) -> None:
        conflicts.append(CompositionConflict(
            path=path, category=category,
            broader=broad.reference, broader_level=broad.level,  # type: ignore[arg-type]
            narrower=narrow.reference, narrower_level=narrow.level,  # type: ignore[arg-type]
            broader_value=old, narrower_value=new,
        ))

    def drop_owned(prefix: ParameterPath) -> None:
        for key in [k for k in owner if k[: len(prefix)] == prefix]:
            del owner[key]

    def owners_under(prefix: ParameterPath) -> list[tuple[ParameterPath, CompositionLayer]]:
        return [(k, lay) for k, lay in owner.items()
                if k[: len(prefix)] == prefix or prefix[: len(k)] == k]

    for layer in stack:
        params = _thaw(layer.spec.parameters)
        items: Iterable[tuple[ParameterPath, Any]] = (
            (((k,), v) for k, v in params.items())
            if merge is MergeStrategy.REPLACE
            else _leaves(params)
        )

        for path, value in items:
            current = _get(merged, path)
            prior = owners_under(path)
            blocked = False
            for prior_path, prior_layer in prior:
                prior_value = _get(merged, prior_path)
                shape_change = prior_path != path
                if shape_change and merge is MergeStrategy.DEEP:
                    conflict(path, "shape", prior_layer, layer, prior_value, value)
                    if strict:
                        blocked = True
                    continue
                if prior_value != value and prior_layer.is_locked(prior_path):
                    conflict(path, "locked", prior_layer, layer, prior_value, value)
                    if strict:
                        blocked = True
            if blocked:
                continue

            if current is not _MISSING and current != value:
                replaced = overridden.setdefault(path, [])
                for _, prior_layer in prior:
                    if prior_layer.level not in replaced:
                        replaced.append(prior_layer.level)  # type: ignore[arg-type]
            # Replace any finer- or coarser-grained ownership with this path.
            for prior_path, _ in prior:
                if prior_path != path:
                    drop_owned(prior_path)
            node = merged
            for seg in path[:-1]:
                if not isinstance(node.get(seg), dict):
                    node[seg] = {}
                node = node[seg]
            node[path[-1]] = value
            owner[path] = layer

    if conflicts and strict:
        first = conflicts[0]
        raise CompositionConflictError(
            "; ".join(c.message for c in conflicts),
            convention_id=first.narrower.convention_id,
            family=family,
            field=".".join(first.path),
            candidates=sorted({str(c.broader.convention_id) for c in conflicts}
                              | {str(c.narrower.convention_id) for c in conflicts}),
        )

    narrowest = stack[-1].spec
    published = [layer.spec.published_at for layer in stack if layer.spec.published_at is not None]
    spec = ConventionSpec(
        convention_id=convention_id or narrowest.convention_id,
        family=family,
        version=version or narrowest.version,
        parameters=merged,
        effective_period=period,
        published_at=max(published) if published else None,
        required_context=frozenset().union(*(layer.spec.required_context for layer in stack)),
        metadata=_merge_metadata(stack),
    )

    provenance = {
        path: ParameterProvenance(
            path=path,
            level=lay.level,  # type: ignore[arg-type]
            convention_id=str(lay.spec.convention_id),
            version=str(lay.spec.version),
            overridden=tuple(lvl for lvl in overridden.get(path, ()) if lvl is not lay.level),
        )
        for path, lay in sorted(owner.items())
    }

    warnings = tuple(f"{c.message} (narrower value applied)" for c in conflicts)
    fp = compute_fingerprint({
        "family": family.value,
        "strategy": merge.value,
        "layers": [
            {"level": lay.level.value, "convention_id": str(lay.spec.convention_id),  # type: ignore[union-attr]
             "version": str(lay.spec.version), "parameters": _thaw(lay.spec.parameters),
             "locked": sorted(".".join(p) for p in lay.locked)}
            for lay in stack
        ],
        "result": {"convention_id": str(spec.convention_id), "version": str(spec.version)},
    })
    return ComposedConvention(
        spec=spec,
        layers=stack,
        strategy=merge,
        provenance=MappingProxyType(provenance),
        conflicts=tuple(conflicts),
        warnings=warnings,
        fingerprint=fp,
    )


def compose_family(
    registry: ConventionRegistry | ConventionRegistrySnapshot,
    family: ConventionFamily | str,
    context: ResolutionContext | ConventionContext | None = None,
    *,
    config: ResolutionConfig | None = None,
    strategy: MergeStrategy | str = MergeStrategy.DEEP,
    convention_id: str | None = None,
    version: str | None = None,
    strict: bool = True,
) -> ComposedConvention:
    """Compose every applicable definition of ``family``, one per resolution level.

    This is the ``INHERITED`` counterpart of :func:`resolution.resolve_family`.
    Candidates go through the same discovery, applicability filtering and
    ranking as resolution. The best-ranked candidate at each level becomes
    that level's layer, and a warning is recorded when others were passed over.

    Global definitions are the base of every inheritance stack, so the default
    config admits them (``allow_global_default=True``). A supplied ``config`` is
    used as given.
    """
    fam = ConventionFamily(family)
    cfg = config or ResolutionConfig(allow_global_default=True)
    eligible, _rejected = filter_candidates(find_candidates(registry, family=fam), context, config=cfg)
    if not eligible:
        raise ConventionNotFoundError(
            f"No applicable {fam.value} conventions to compose", family=fam
        )

    by_level: dict[ResolutionLevel, list[Any]] = {}
    for ev in eligible:
        by_level.setdefault(ev.level, []).append(ev)

    chosen: list[CompositionLayer] = []
    notes: list[str] = []
    for level, group in by_level.items():
        ranked = rank_candidates(group, family=fam, config=cfg, context=context)
        top = ranked[0]
        chosen.append(CompositionLayer(top.spec, level=level, provider_id=top.provider_id))
        if len(ranked) > 1:
            skipped = ", ".join(f"{ev.spec.convention_id}@{ev.spec.version}" for ev in ranked[1:])
            notes.append(
                f"{level.value}: used {top.spec.convention_id}@{top.spec.version}, passed over {skipped}"
            )

    conv_ctx = context if isinstance(context, ConventionContext) else None
    result = compose_layers(
        chosen, strategy=strategy, convention_id=convention_id, version=version,
        context=conv_ctx, strict=strict,
    )
    if not notes:
        return result
    return ComposedConvention(
        spec=result.spec, layers=result.layers, strategy=result.strategy,
        provenance=result.provenance, conflicts=result.conflicts,
        warnings=(*result.warnings, *notes), fingerprint=result.fingerprint,
    )


def explain_composition(composed: ComposedConvention) -> str:
    """Render a plain-text report of layers, effective values and their sources."""
    if not isinstance(composed, ComposedConvention):
        raise TypeError("Expected ComposedConvention")
    spec = composed.spec
    lines = [
        f"Composed {composed.family.value} convention {spec.convention_id}@{spec.version}",
        f"Strategy: {composed.strategy.value}",
        f"Fingerprint: {composed.fingerprint}",
        "",
        "Layers (broadest first):",
    ]
    for layer in composed.layers:
        lock = " [mandatory]" if layer.mandatory else (
            f" [locked: {', '.join(sorted('.'.join(p) for p in layer.locked))}]" if layer.locked else ""
        )
        lines.append(f"  {layer.level.value:<17} {layer.spec.convention_id}@{layer.spec.version}{lock}")  # type: ignore[union-attr]
    lines += ["", "Parameters:"]
    for path, prov in composed.provenance.items():
        value = _get(_thaw(spec.parameters), path)
        replaced = f" (replaces {', '.join(lvl.value for lvl in prov.overridden)})" if prov.overridden else ""
        lines.append(f"  {prov.key} = {value!r}  <- {prov.level.value} {prov.convention_id}{replaced}")
    if composed.conflicts:
        lines += ["", "Conflicts:"]
        lines += [f"  {c.message}" for c in composed.conflicts]
    if composed.warnings:
        lines += ["", "Warnings:"]
        lines += [f"  {w}" for w in composed.warnings]
    return "\n".join(lines)
