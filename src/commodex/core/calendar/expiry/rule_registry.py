"""Independent append-only lifecycle registries with atomic publication."""

from dataclasses import dataclass
from threading import RLock

from ..lifecycle.types import (
    ContractDateRule,
    ContractOverride,
    ContractReference,
    LifecycleDefinition,
    LifecycleError,
    ListingSnapshot,
    MissingLifecycleInput,
    content_hash,
    instant,
)


def visible(record, as_of, recorded_as_of=None):
    if as_of is None:
        return True
    recorded_as_of = as_of if recorded_as_of is None else recorded_as_of
    return (
        record.published_at is not None
        and record.recorded_at is not None
        and record.published_at <= as_of
        and record.recorded_at <= recorded_as_of
    )


@dataclass(frozen=True, slots=True)
class ExpiryRegistrySnapshot:
    rules: tuple[ContractDateRule, ...] = ()
    definitions: tuple[LifecycleDefinition, ...] = ()
    contracts: tuple[ContractReference, ...] = ()
    overrides: tuple[ContractOverride, ...] = ()
    listings: tuple[ListingSnapshot, ...] = ()

    def __post_init__(self):
        for name in ("rules", "definitions", "contracts", "overrides", "listings"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        keys = [(r.rule_id, r.version) for r in self.rules]
        if len(set(keys)) != len(keys):
            raise LifecycleError("Duplicate rule version.")
        identities = {}
        for rule in self.rules:
            identity = rule.product_id, rule.event_type, rule.occurrence_index
            if rule.rule_id in identities and identities[rule.rule_id] != identity:
                raise LifecycleError(
                    "A rule ID cannot change product, event or occurrence across versions."
                )
            identities[rule.rule_id] = identity
        for values, key in (
            (self.contracts, lambda c: c.contract_id),
            (self.definitions, lambda d: (d.product_id, d.version)),
            (self.overrides, lambda o: o.override_id),
            (self.listings, lambda s: (s.contract_id, s.listing_version)),
        ):
            identifiers = [key(v) for v in values]
            if len(set(identifiers)) != len(identifiers):
                raise LifecycleError("Duplicate lifecycle record.")
        rules_by_id = {r.rule_id: r for r in self.rules}
        for definition in self.definitions:
            for rule_id in definition.rule_ids:
                if (
                    rule_id not in rules_by_id
                    or rules_by_id[rule_id].product_id != definition.product_id
                ):
                    raise LifecycleError(
                        "Lifecycle rule missing or belongs to another product."
                    )
        overrides = {o.override_id: o for o in self.overrides}
        for override in self.overrides:
            for old_id in override.supersedes:
                old = overrides.get(old_id)
                if old is None or (
                    old.contract_id,
                    old.event_type,
                    old.occurrence_index,
                ) != (
                    override.contract_id,
                    override.event_type,
                    override.occurrence_index,
                ):
                    raise LifecycleError(
                        "Superseded override must target the same event."
                    )
                if (
                    old.published_at > override.published_at
                    or old.recorded_at > override.recorded_at
                    or old_id == override.override_id
                ):
                    raise LifecycleError(
                        "Override supersession must follow information availability."
                    )
        visited, active = set(), set()

        def visit(identifier):
            if identifier in active:
                raise LifecycleError("Circular override supersession.")
            if identifier in visited:
                return
            if len(active) >= 128:
                raise LifecycleError("Override supersession depth limit exceeded.")
            active.add(identifier)
            for previous in overrides[identifier].supersedes:
                visit(previous)
            active.remove(identifier)
            visited.add(identifier)

        for identifier in overrides:
            visit(identifier)

    def registry_hash(self):
        return content_hash(self)

    def get_rule(
        self, rule_id, *, on_date, as_of=None, recorded_as_of=None, version=None
    ):
        as_of = None if as_of is None else instant(as_of)
        recorded_as_of = None if recorded_as_of is None else instant(recorded_as_of)
        if as_of is None and recorded_as_of is not None:
            raise LifecycleError("recorded_as_of requires as_of.")
        candidates = [
            r
            for r in self.rules
            if r.rule_id == rule_id
            and (version is None or r.version == version)
            and r.effective_from <= on_date
            and (r.effective_to is None or on_date < r.effective_to)
            and visible(r, as_of, recorded_as_of)
        ]
        if not candidates:
            raise MissingLifecycleInput(f"No eligible rule version for {rule_id}.")
        # Publication order is explicit; ambiguous amendments cannot silently win by tuple order.
        rank = lambda r: (
            r.published_at is not None,
            r.published_at,
            r.recorded_at is not None,
            r.recorded_at,
        )
        candidates.sort(key=rank)
        if len(candidates) > 1 and rank(candidates[-1]) == rank(candidates[-2]):
            raise LifecycleError("Conflicting rule versions.")
        return candidates[-1]

    def get_contract(self, contract_id):
        found = next((c for c in self.contracts if c.contract_id == contract_id), None)
        if found is None:
            raise MissingLifecycleInput(f"Unknown contract {contract_id}.")
        return found

    def get_definition(
        self, product_id, version=None, *, on_date=None, as_of=None, recorded_as_of=None
    ):
        candidates = [
            d
            for d in self.definitions
            if d.product_id == product_id
            and (version is None or d.version == version)
            and (
                on_date is None
                or d.effective_from <= on_date
                and (d.effective_to is None or on_date < d.effective_to)
            )
            and visible(d, as_of, recorded_as_of)
        ]
        if not candidates:
            raise MissingLifecycleInput(f"No lifecycle definition for {product_id}.")
        rank = lambda d: (
            d.published_at is not None,
            d.published_at,
            d.recorded_at is not None,
            d.recorded_at,
        )
        candidates.sort(key=rank)
        if len(candidates) > 1 and rank(candidates[-1]) == rank(candidates[-2]):
            raise LifecycleError("Conflicting lifecycle definition versions.")
        return candidates[-1]


class ExpiryRuleRegistry:
    def __init__(self, snapshot=None):
        self._snapshot = ExpiryRegistrySnapshot() if snapshot is None else snapshot
        if not isinstance(self._snapshot, ExpiryRegistrySnapshot):
            raise TypeError("Expected ExpiryRegistrySnapshot.")
        self._lock = RLock()
        self._frozen = False

    def snapshot(self):
        with self._lock:
            return self._snapshot

    def register_many(
        self, *, rules=(), definitions=(), contracts=(), overrides=(), listings=()
    ):
        # Construct and validate before publishing; failure leaves the old snapshot intact.
        with self._lock:
            if self._frozen:
                raise LifecycleError("Expiry registry is frozen.")
            old = self._snapshot
            additions = (
                tuple(rules),
                tuple(definitions),
                tuple(contracts),
                tuple(overrides),
                tuple(listings),
            )
            expected = (
                ContractDateRule,
                LifecycleDefinition,
                ContractReference,
                ContractOverride,
                ListingSnapshot,
            )
            if any(
                any(not isinstance(v, cls) for v in group)
                for group, cls in zip(additions, expected)
            ):
                raise TypeError("Incorrect lifecycle registration record type.")
            new = ExpiryRegistrySnapshot(
                *(
                    getattr(old, name) + group
                    for name, group in zip(
                        ("rules", "definitions", "contracts", "overrides", "listings"),
                        additions,
                    )
                )
            )
            self._snapshot = new
            return new

    def register_rule(self, rule):
        self.register_many(rules=(rule,))
        return rule

    def register_definition(self, definition):
        self.register_many(definitions=(definition,))
        return definition

    def register_contract(self, contract):
        self.register_many(contracts=(contract,))
        return contract

    def register_override(self, override):
        self.register_many(overrides=(override,))
        return override

    def register_listing(self, snapshot):
        self.register_many(listings=(snapshot,))
        return snapshot

    def freeze(self):
        with self._lock:
            self._frozen = True

    def is_frozen(self):
        with self._lock:
            return self._frozen

    def clone(self):
        return ExpiryRuleRegistry(self.snapshot())

    def registry_hash(self):
        return self.snapshot().registry_hash()


DEFAULT_EXPIRY_REGISTRY = ExpiryRuleRegistry()


def registry_snapshot(registry=None):
    registry = DEFAULT_EXPIRY_REGISTRY if registry is None else registry
    if isinstance(registry, ExpiryRuleRegistry):
        return registry.snapshot()
    if not isinstance(registry, ExpiryRegistrySnapshot):
        raise TypeError("Expected an expiry registry or snapshot.")
    return registry
