"""Thread-safe, snapshot-backed specification registry with external providers and aliases (Section 19.1)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from threading import RLock
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from ...core.calendar.types import UTCTimestamp
from .delivery import DeliverySpecification
from .enums import CommoditySector, InstrumentType
from .exceptions import (
    InvalidSpecificationProviderResponseError,
    SpecificationProviderError,
)
from .identifiers import (
    CommodityId,
    GradeId,
    InstrumentId,
    LocationId,
    ProductId,
    SpecificationId,
    SpecificationVersion,
    VenueId,
    _text,
)
from .protocols import (
    ProductSpecificationProvider,
    ProviderCapability,
    SpecificationPage,
    SpecificationProviderProtocol as StructuredSpecificationProviderProtocol,
    validate_provider_interface,
)
from .quality import QualitySpecification
from .serialisation import fingerprint as compute_fingerprint
from .types import (
    ProductSpecification,
    SpecificationContext,
    SpecificationOverride,
    SpecificationReference,
    SpecificationResolution,
    SpecificationSnapshot,
)

__all__ = [
    "AliasEntry",
    "RegistrySnapshot",
    "SpecificationProviderProtocol",
    "SpecificationRegistry",
]


@runtime_checkable
class SpecificationProviderProtocol(Protocol):
    """External specification provider socket."""

    def list_specifications(self) -> Iterable[ProductSpecification]: ...


@dataclass(frozen=True, slots=True)
class AliasEntry:
    """Effective-dated alias mapping ``alias -> target_specification_id``."""

    alias: str
    target_specification_id: str
    effective_from: date | None = None
    effective_to: date | None = None

    def __post_init__(self) -> None:
        a = _text(self.alias, "alias")
        t = str(SpecificationId(self.target_specification_id))
        if a == t:
            raise ValueError(f"Alias {a!r} cannot target itself")
        if self.effective_from is not None and type(self.effective_from) is not date:
            raise TypeError("effective_from must be an exact date")
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise TypeError("effective_to must be an exact date")
        if self.effective_from is not None and self.effective_to is not None and self.effective_from >= self.effective_to:
            raise ValueError("effective_from must precede effective_to")
        object.__setattr__(self, "alias", a)
        object.__setattr__(self, "target_specification_id", t)

    def applies_on(self, effective_date: date | None) -> bool:
        if effective_date is None:
            return True
        if self.effective_from is not None and effective_date < self.effective_from:
            return False
        if self.effective_to is not None and effective_date >= self.effective_to:
            return False
        return True


@dataclass(frozen=True, slots=True)
class RegistrySnapshot:
    """Immutable, fingerprinted registry snapshot preserving specifications, aliases, and providers."""

    snapshot_id: str
    created_at: datetime
    specifications: tuple[ProductSpecification, ...]
    aliases: tuple[AliasEntry, ...] = ()
    provider_ids: tuple[str, ...] = ()
    fingerprint: str = ""

    def __post_init__(self) -> None:
        ordered_specs = tuple(
            sorted(
                self.specifications,
                key=lambda s: (str(s.specification_id), str(s.version)),
            )
        )
        object.__setattr__(self, "specifications", ordered_specs)
        object.__setattr__(self, "aliases", tuple(self.aliases))
        object.__setattr__(self, "provider_ids", tuple(sorted(set(self.provider_ids))))
        if not self.fingerprint:
            fp_payload = {
                "specs": [
                    (str(s.specification_id), str(s.version), compute_fingerprint(s))
                    for s in ordered_specs
                ],
                "aliases": [
                    (a.alias, a.target_specification_id, str(a.effective_from), str(a.effective_to))
                    for a in self.aliases
                ],
                "providers": list(self.provider_ids),
            }
            object.__setattr__(self, "fingerprint", compute_fingerprint(fp_payload))


def _extract_grades(spec: ProductSpecification) -> tuple[str, ...]:
    out: list[str] = []
    if isinstance(spec.quality, QualitySpecification):
        out.append(str(spec.quality.grade.grade_id))
    elif isinstance(spec.quality, Mapping):
        for k in ("grade_id", "grade"):
            v = spec.quality.get(k)
            if isinstance(v, str) and v.strip():
                out.append(v.strip())
    return tuple(dict.fromkeys(out))


def _extract_locations(spec: ProductSpecification) -> tuple[str, ...]:
    out: list[str] = []
    if isinstance(spec.delivery, DeliverySpecification):
        locs = getattr(spec.delivery, "eligible_locations", None)
        if locs is not None and hasattr(locs, "locations"):
            for item in locs.locations:
                lid = getattr(item, "location_id", None)
                if lid is not None:
                    out.append(str(lid))
    elif isinstance(spec.delivery, Mapping):
        for k in ("location_id", "delivery_location", "location", "hub", "terminal"):
            v = spec.delivery.get(k)
            if isinstance(v, str) and v.strip():
                out.append(v.strip())
    if spec.contractual is not None and hasattr(spec.contractual, "referenced_locations"):
        out.extend(spec.contractual.referenced_locations)
    return tuple(dict.fromkeys(out))


class SpecificationRegistry:
    """Thread-safe specification registry with atomic registration, snapshots, aliases, and providers."""

    def __init__(self, specifications: Iterable[ProductSpecification] = ()) -> None:
        self._lock = RLock()
        self._snapshot = SpecificationSnapshot()
        self._aliases: list[AliasEntry] = []
        self._providers: dict[str, tuple[int, SpecificationProviderProtocol]] = {}
        self._revision: int = 0
        initial = tuple(specifications)
        if initial:
            self.register_many(initial)

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def snapshot(self) -> SpecificationSnapshot:
        """Return an immutable :class:`SpecificationSnapshot` of currently registered specs."""
        with self._lock:
            return self._combined_snapshot_locked()

    def _yield_provider_specifications(self, pid: str, prov: Any) -> list[ProductSpecification]:
        items: list[Any] = []
        if callable(getattr(prov, "list_specifications", None)):
            items.extend(prov.list_specifications())
        elif callable(getattr(prov, "list_products", None)):
            page = prov.list_products()
            raw_items = page.items if isinstance(page, SpecificationPage) else page
            for entry in raw_items:
                if isinstance(entry, ProductSpecification):
                    items.append(entry)
                elif isinstance(entry, str) and callable(getattr(prov, "get_product", None)):
                    items.append(prov.get_product(entry))
                else:
                    raise InvalidSpecificationProviderResponseError(
                        f"Provider {pid!r} yielded unsupported item {type(entry).__name__!r}",
                        provider_id=pid,
                        expected="ProductSpecification",
                        actual=type(entry).__name__,
                    )
        out: list[ProductSpecification] = []
        for item in items:
            if not isinstance(item, ProductSpecification):
                raise InvalidSpecificationProviderResponseError(
                    f"Provider {pid!r} yielded non-ProductSpecification {type(item).__name__!r}",
                    provider_id=pid,
                    expected="ProductSpecification",
                    actual=type(item).__name__,
                )
            out.append(item)
        return out

    def _combined_snapshot_locked(self) -> SpecificationSnapshot:
        local = list(self._snapshot.specifications)
        seen_refs = {s.reference for s in local}
        for pid, (_prio, prov) in sorted(self._providers.items(), key=lambda kv: (-kv[1][0], kv[0])):
            for item in self._yield_provider_specifications(pid, prov):
                if item.reference not in seen_refs:
                    local.append(item)
                    seen_refs.add(item.reference)
        ordered = tuple(sorted(local, key=lambda s: (str(s.specification_id), str(s.version))))
        return SpecificationSnapshot(ordered)

    def _resolve_alias_locked(self, identifier: str, *, effective_date: date | None = None) -> str:
        cursor = _text(identifier, "identifier")
        visited = {cursor}
        while True:
            matches = [a for a in self._aliases if a.alias == cursor and a.applies_on(effective_date)]
            if not matches:
                return cursor
            chosen = matches[-1]
            if chosen.target_specification_id in visited:
                raise ValueError(f"Circular specification alias detected involving {cursor!r}")
            visited.add(chosen.target_specification_id)
            cursor = chosen.target_specification_id

    def register(
        self,
        specification: ProductSpecification,
        *,
        overwrite: bool = False,
        aliases: Iterable[str] = (),
    ) -> None:
        """Atomically register a validated :class:`ProductSpecification`."""
        if not isinstance(specification, ProductSpecification):
            raise TypeError("Expected a ProductSpecification")
        alias_entries = [AliasEntry(a, str(specification.specification_id)) for a in aliases]
        with self._lock:
            existing = list(self._snapshot.specifications)
            if overwrite:
                existing = [s for s in existing if s.reference != specification.reference]
            new_snap = SpecificationSnapshot((*existing, specification))
            # Check alias cycles before committing
            prior_aliases = list(self._aliases)
            self._aliases.extend(alias_entries)
            try:
                for entry in alias_entries:
                    self._resolve_alias_locked(entry.alias)
            except Exception:
                self._aliases = prior_aliases
                raise
            self._snapshot = new_snap
            self._revision += 1

    def register_many(
        self,
        specifications: Iterable[ProductSpecification],
        *,
        overwrite: bool = False,
    ) -> None:
        """Atomically register a batch of specifications (all-or-nothing)."""
        batch = tuple(specifications)
        if any(not isinstance(s, ProductSpecification) for s in batch):
            raise TypeError("All items in register_many must be ProductSpecification instances")
        with self._lock:
            existing = list(self._snapshot.specifications)
            if overwrite:
                batch_refs = {s.reference for s in batch}
                existing = [s for s in existing if s.reference not in batch_refs]
            # Raises ValueError before touching self._snapshot if any duplicate exists
            new_snap = SpecificationSnapshot((*existing, *batch))
            self._snapshot = new_snap
            self._revision += 1

    def unregister(self, reference: SpecificationReference | str) -> tuple[ProductSpecification, ...]:
        """Remove a specification (exact version or all versions of an ID) and return removed items."""
        if isinstance(reference, str):
            ref = SpecificationReference(SpecificationId(reference))
        elif isinstance(reference, SpecificationReference):
            ref = reference
        else:
            raise TypeError("Expected SpecificationReference or specification_id string")
        with self._lock:
            kept: list[ProductSpecification] = []
            removed: list[ProductSpecification] = []
            for spec in self._snapshot.specifications:
                match = spec.specification_id == ref.specification_id and (
                    ref.version is None or spec.version == ref.version
                )
                if match:
                    removed.append(spec)
                else:
                    kept.append(spec)
            if not removed:
                raise LookupError(f"Specification {reference!r} not found in registry")
            self._snapshot = SpecificationSnapshot(tuple(kept))
            self._revision += 1
            return tuple(removed)

    def contains(self, reference: SpecificationReference | str) -> bool:
        """Return True if ``reference`` exists in the registry or any registered provider."""
        if isinstance(reference, str):
            with self._lock:
                resolved = self._resolve_alias_locked(reference)
                specs = self._combined_snapshot_locked().specifications
                return any(str(s.specification_id) == resolved for s in specs)
        if isinstance(reference, SpecificationReference):
            with self._lock:
                resolved = self._resolve_alias_locked(str(reference.specification_id))
                specs = self._combined_snapshot_locked().specifications
                return any(
                    str(s.specification_id) == resolved
                    and reference.version in (None, s.version)
                    for s in specs
                )
        raise TypeError("Expected SpecificationReference or str")

    def get(
        self,
        reference: SpecificationReference | str,
        *,
        effective_date: date | None = None,
        as_of: datetime | None = None,
    ) -> ProductSpecification:
        """Retrieve a unique specification matching ``reference`` and optional temporal filters."""
        if isinstance(reference, str):
            version = None
            raw_id = reference
        elif isinstance(reference, SpecificationReference):
            version = str(reference.version) if reference.version is not None else None
            raw_id = str(reference.specification_id)
        else:
            raise TypeError("Expected SpecificationReference or str")
        return self.get_specification(raw_id, version=version, effective_date=effective_date, as_of=as_of)

    def get_specification(
        self,
        specification_id: str,
        *,
        version: str | None = None,
        effective_date: date | None = None,
        as_of: datetime | None = None,
    ) -> ProductSpecification:
        """Retrieve a unique specification by ID (resolving aliases), optional version, and date/as_of."""
        with self._lock:
            resolved_id = self._resolve_alias_locked(specification_id, effective_date=effective_date)
            specs = self._combined_snapshot_locked().specifications
        ctx = SpecificationContext(effective_date=effective_date, as_of=as_of)
        filter_temporal = effective_date is not None or as_of is not None or version is None
        matches = [
            s
            for s in specs
            if str(s.specification_id) == resolved_id
            and (version is None or str(s.version) == str(version))
            and (not filter_temporal or s.applies_to(ctx))
        ]
        if not matches:
            raise LookupError(f"No applicable specification found for {specification_id!r}")
        if len(matches) > 1:
            raise ValueError(f"Ambiguous specification matches for {specification_id!r}")
        return matches[0]

    def get_product(
        self,
        product_id: ProductId | str,
        *,
        effective_date: date | None = None,
        as_of: datetime | None = None,
    ) -> ProductSpecification:
        """Retrieve a unique product specification by ``product_id``."""
        pid = ProductId(product_id)
        ctx = SpecificationContext(effective_date=effective_date, as_of=as_of)
        with self._lock:
            specs = self._combined_snapshot_locked().specifications
        matches = [s for s in specs if s.product_id == pid and s.applies_to(ctx)]
        if not matches:
            raise LookupError(f"Product {pid!r} not found")
        if len(matches) > 1:
            raise ValueError(f"Ambiguous product specifications for {pid!r}")
        return matches[0]

    def get_instrument(
        self,
        instrument_id: InstrumentId | str,
        *,
        effective_date: date | None = None,
        as_of: datetime | None = None,
    ) -> ProductSpecification:
        """Retrieve a specification by instrument identifier (matching parameter or specification_id)."""
        iid = str(InstrumentId(instrument_id))
        ctx = SpecificationContext(effective_date=effective_date, as_of=as_of)
        with self._lock:
            resolved_id = self._resolve_alias_locked(iid, effective_date=effective_date)
            specs = self._combined_snapshot_locked().specifications
        matches = [
            s
            for s in specs
            if (
                str(s.specification_id) == resolved_id
                or str(s.parameters.get("instrument_id", "")) == iid
            )
            and s.applies_to(ctx)
        ]
        if not matches:
            raise LookupError(f"Instrument {iid!r} not found")
        if len(matches) > 1:
            raise ValueError(f"Ambiguous instrument specifications for {iid!r}")
        return matches[0]

    def get_effective_version(
        self,
        specification_id: str,
        effective_date: date,
        *,
        as_of: datetime | None = None,
    ) -> ProductSpecification:
        """Return the specification version effective on ``effective_date`` (and optional ``as_of``)."""
        if type(effective_date) is not date:
            raise TypeError("effective_date must be an exact date")
        return self.get_specification(specification_id, effective_date=effective_date, as_of=as_of)

    def list_products(
        self,
        *,
        sector: CommoditySector | str | None = None,
        commodity_id: CommodityId | str | None = None,
    ) -> tuple[ProductSpecification, ...]:
        """List specifications in deterministic order, optionally filtered by sector or commodity."""
        target_sector = CommoditySector(sector) if sector is not None else None
        target_comm = CommodityId(commodity_id) if commodity_id is not None else None
        with self._lock:
            specs = self._combined_snapshot_locked().specifications
        filtered = [
            s
            for s in specs
            if (target_sector is None or s.commodity_sector is target_sector)
            and (target_comm is None or s.commodity_id == target_comm)
        ]
        return tuple(sorted(filtered, key=lambda s: (str(s.product_id), str(s.specification_id), str(s.version))))

    def list_instruments(
        self,
        *,
        product_id: ProductId | str | None = None,
        instrument_type: InstrumentType | str | None = None,
    ) -> tuple[ProductSpecification, ...]:
        """List instrument specifications deterministically by product or instrument type."""
        target_pid = ProductId(product_id) if product_id is not None else None
        target_it = InstrumentType(instrument_type) if instrument_type is not None else None
        with self._lock:
            specs = self._combined_snapshot_locked().specifications
        filtered = [
            s
            for s in specs
            if (target_pid is None or s.product_id == target_pid)
            and (target_it is None or s.instrument_type is target_it)
        ]
        return tuple(sorted(filtered, key=lambda s: (str(s.specification_id), str(s.version))))

    def list_commodities(self) -> tuple[CommodityId, ...]:
        with self._lock:
            specs = self._combined_snapshot_locked().specifications
        return tuple(sorted({s.commodity_id for s in specs}, key=str))

    def list_venues(self) -> tuple[VenueId, ...]:
        with self._lock:
            specs = self._combined_snapshot_locked().specifications
        return tuple(sorted({s.venue_id for s in specs if s.venue_id is not None}, key=str))

    def list_grades(self, *, commodity_id: CommodityId | str | None = None) -> tuple[str, ...]:
        target_comm = CommodityId(commodity_id) if commodity_id is not None else None
        with self._lock:
            specs = self._combined_snapshot_locked().specifications
        grades: set[str] = set()
        for s in specs:
            if target_comm is not None and s.commodity_id != target_comm:
                continue
            grades.update(_extract_grades(s))
        return tuple(sorted(grades))

    def list_locations(self, *, commodity_id: CommodityId | str | None = None) -> tuple[str, ...]:
        target_comm = CommodityId(commodity_id) if commodity_id is not None else None
        with self._lock:
            specs = self._combined_snapshot_locked().specifications
        locs: set[str] = set()
        for s in specs:
            if target_comm is not None and s.commodity_id != target_comm:
                continue
            locs.update(_extract_locations(s))
        return tuple(sorted(locs))

    def register_provider(
        self,
        provider: Any,
        *,
        provider_id: str | None = None,
        priority: int = 0,
    ) -> str:
        """Register an external specification provider socket (supports both capability and list providers)."""
        is_legacy = isinstance(provider, SpecificationProviderProtocol)
        is_structured = isinstance(provider, StructuredSpecificationProviderProtocol)
        if not is_legacy and not is_structured:
            raise SpecificationProviderError(
                "provider must implement SpecificationProviderProtocol or list_specifications()",
                provider_id=provider_id,
            )
        if is_structured:
            validate_provider_interface(provider)
        pid = _text(provider_id or getattr(provider, "provider_id", type(provider).__name__), "provider_id")
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise TypeError("priority must be an integer")
        with self._lock:
            self._providers[pid] = (priority, provider)
            self._revision += 1
            return pid

    def unregister_provider(self, provider_id: str) -> None:
        pid = _text(provider_id, "provider_id")
        with self._lock:
            if pid not in self._providers:
                raise KeyError(f"Specification provider {pid!r} is not registered")
            del self._providers[pid]
            self._revision += 1

    def register_alias(
        self,
        alias: str,
        target_specification_id: str,
        *,
        effective_from: date | None = None,
        effective_to: date | None = None,
    ) -> AliasEntry:
        """Register an effective-dated product/specification alias with atomic cycle detection."""
        entry = AliasEntry(
            alias=alias,
            target_specification_id=target_specification_id,
            effective_from=effective_from,
            effective_to=effective_to,
        )
        with self._lock:
            self._aliases.append(entry)
            try:
                self._resolve_alias_locked(entry.alias, effective_date=effective_from)
            except Exception:
                self._aliases.pop()
                raise
            self._revision += 1
            return entry

    def resolve_alias(self, alias: str, *, effective_date: date | None = None) -> str:
        """Resolve an alias chain to its canonical specification ID."""
        with self._lock:
            return self._resolve_alias_locked(alias, effective_date=effective_date)

    def create_snapshot(self, *, snapshot_id: str | None = None) -> RegistrySnapshot:
        """Atomically capture an immutable, fingerprinted :class:`RegistrySnapshot`."""
        with self._lock:
            snap_id = _text(snapshot_id, "snapshot_id") if snapshot_id is not None else f"snap-rev-{self._revision}"
            combined = self._combined_snapshot_locked()
            return RegistrySnapshot(
                snapshot_id=snap_id,
                created_at=datetime.now(UTC),
                specifications=combined.specifications,
                aliases=tuple(self._aliases),
                provider_ids=tuple(self._providers.keys()),
            )

    def restore_snapshot(self, snapshot: RegistrySnapshot | SpecificationSnapshot) -> None:
        """Atomically restore registry state from an immutable snapshot."""
        if isinstance(snapshot, RegistrySnapshot):
            new_spec_snap = SpecificationSnapshot(snapshot.specifications)
            new_aliases = list(snapshot.aliases)
        elif isinstance(snapshot, SpecificationSnapshot):
            new_spec_snap = snapshot
            new_aliases = []
        else:
            raise TypeError("Expected RegistrySnapshot or SpecificationSnapshot")
        with self._lock:
            self._snapshot = new_spec_snap
            self._aliases = new_aliases
            self._revision += 1

    def resolve(
        self,
        reference: SpecificationReference | str,
        *,
        context: SpecificationContext = SpecificationContext(),
        override: SpecificationOverride | None = None,
    ) -> SpecificationResolution:
        """Backward-compatible single-reference resolution against an immutable snapshot."""
        if isinstance(reference, str):
            reference = SpecificationReference(
                SpecificationId(self.resolve_alias(reference, effective_date=context.effective_date))
            )
        return self.snapshot().resolve(reference, context=context, override=override)
